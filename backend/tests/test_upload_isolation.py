"""P10-B : un téléversement ne bloque ni la boucle d'événements ni le pool de connexions."""

import asyncio
import threading
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.authz import uploads
from app.core.config import get_settings
from app.core.db import get_engine
from app.hse import inspections
from app.legal import router as legal_router
from app.legal.malware_scan import ScanVerdict
from tests.conftest import API, Api
from tests.test_hse_inspections import JPEG, MemoryStore, World, _inspect, _template, w  # noqa: F401
from tests.test_iot_review_state import revoke_roles

PDF = b"%PDF-1.7\n%%EOF\n"


class WaitingScanner:
    """Antivirus lent : rend la main quand l'API a répondu à quelqu'un d'autre, sinon après 3 s."""

    def __init__(self) -> None:
        self.entered, self.release = threading.Event(), threading.Event()
        self.released = False

    def scan(self, _content: bytes) -> ScanVerdict:
        self.entered.set()
        self.released = self.release.wait(3)
        return ScanVerdict.CLEAN


@pytest.fixture
def scanner(monkeypatch: pytest.MonkeyPatch) -> WaitingScanner:
    scanner, store = WaitingScanner(), MemoryStore()
    monkeypatch.setattr(inspections, "build_evidence_store", lambda _settings: store)
    monkeypatch.setattr(inspections, "build_evidence_scanner", lambda _settings: scanner)
    enabled = get_settings().model_copy(
        update={"legal_malware_scan_enabled": True, "legal_object_storage_enabled": True}
    )
    monkeypatch.setattr(legal_router, "get_settings", lambda: enabled)
    monkeypatch.setattr(legal_router, "build_private_contract_store", lambda _settings: store)
    monkeypatch.setattr(legal_router, "build_contract_malware_scanner", lambda _settings: scanner)
    return scanner


@pytest.fixture(params=["evidence", "contract"])
def upload(request: pytest.FixtureRequest, client: TestClient, w: World, api: Api) -> dict[str, object]:  # noqa: F811
    if request.param == "evidence":
        template = _template(client, w, f"UP-{threading.get_ident()}").json()
        inspection = _inspect(client, w, template).json()["hse_inspection_id"]
        return {
            "url": f"{API}/hse/inspections/{inspection}/evidence",
            "headers": {**w.mechanic.headers, "Content-Type": "image/jpeg"},
            "content": JPEG,
        }
    contract = client.post(
        f"{API}/legal-contracts",
        headers=w.ops.headers,
        json={
            "site_id": str(w.t.sites["S1"]),
            "reference": f"UP-{request.node.name[:20]}",
            "title": "Contrat fictif",
            "contract_type": "TRANSPORT",
            "counterparty_name": "Entreprise fictive",
        },
    )
    assert contract.status_code == 201, contract.text
    return {
        "url": f"{API}/legal-contracts/{contract.json()['contract_id']}/documents",
        "headers": {**w.ops.headers, "Content-Type": "application/pdf", "X-Filename": "contrat.pdf"},
        "content": PDF,
    }


def _async_client(client: TestClient) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=client.app), base_url="http://testserver")


def test_api_still_answers_during_the_malware_scan(
    client: TestClient, scanner: WaitingScanner, upload: dict[str, object]
) -> None:
    async def scenario() -> httpx.Response:
        async with _async_client(client) as http:
            task = asyncio.create_task(http.post(**upload))  # type: ignore[arg-type]
            while not scanner.entered.is_set():
                assert not task.done(), task.result().text
                await asyncio.sleep(0.01)
            assert (await http.get(f"{API}/health")).status_code == 200
            scanner.release.set()
            return await task

    response = asyncio.run(scenario())
    assert scanner.released, "la boucle d'événements est restée bloquée pendant l'analyse"
    assert response.status_code == 201, response.text


def test_slow_reception_holds_no_database_connection(
    client: TestClient, scanner: WaitingScanner, upload: dict[str, object]
) -> None:
    scanner.release.set()
    content, held = upload["content"], []
    assert isinstance(content, bytes)

    async def slow() -> AsyncIterator[bytes]:
        yield content[:4]
        await asyncio.sleep(0.05)
        held.append(get_engine().pool.checkedout())  # type: ignore[attr-defined]
        yield content[4:]

    async def scenario() -> httpx.Response:
        async with _async_client(client) as http:
            return await http.post(**{**upload, "content": slow()})  # type: ignore[arg-type]

    response = asyncio.run(scenario())
    assert response.status_code == 201, response.text
    assert held == [0]


def test_reception_is_bounded_in_time(
    client: TestClient,
    scanner: WaitingScanner,
    upload: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(uploads, "UPLOAD_TIMEOUT_SECONDS", 0.05)

    async def stalled() -> AsyncIterator[bytes]:
        yield b"%"
        await asyncio.sleep(5)
        yield b"P"

    async def scenario() -> httpx.Response:
        async with _async_client(client) as http:
            return await http.post(**{**upload, "content": stalled()})  # type: ignore[arg-type]

    response = asyncio.run(scenario())
    assert response.status_code == 422 and "trop lente" in response.json()["message_fr"]
    assert not scanner.entered.is_set()


def test_rights_lost_during_reception_stop_the_upload(
    client: TestClient,
    scanner: WaitingScanner,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    author = api.user(w.t, "MECHANIC", "SITE", "S1")
    template = _template(client, w, "UP-DROITS").json()
    inspection = _inspect(client, w, template, headers=author.headers).json()["hse_inspection_id"]

    async def interrupted() -> AsyncIterator[bytes]:
        yield JPEG[:4]
        await asyncio.to_thread(revoke_roles, client, w.t, author.user_id)
        yield JPEG[4:]

    async def scenario() -> httpx.Response:
        async with _async_client(client) as http:
            return await http.post(
                f"{API}/hse/inspections/{inspection}/evidence",
                headers={**author.headers, "Content-Type": "image/jpeg"},
                content=interrupted(),
            )

    assert asyncio.run(scenario()).status_code == 403
    assert not scanner.entered.is_set()


def test_uploads_are_rate_limited_per_user(
    client: TestClient,
    scanner: WaitingScanner,
    upload: dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    w: World,  # noqa: F811
) -> None:
    """Le refus tombe avant la réception ; un autre compte n'est pas pénalisé."""
    scanner.release.set()
    monkeypatch.setattr(uploads, "UPLOAD_RATE_LIMIT", 2)
    results = [client.post(**upload) for _ in range(3)]  # type: ignore[arg-type]
    assert [r.status_code for r in results] == [201, 201, 429]
    assert results[2].headers["Retry-After"] == "60"
    read = []

    async def body() -> AsyncIterator[bytes]:
        read.append(True)
        yield b"x"

    async def scenario() -> httpx.Response:
        async with _async_client(client) as http:
            return await http.post(**{**upload, "content": body()})  # type: ignore[arg-type]

    assert asyncio.run(scenario()).status_code == 429
    assert read == []
    colleague = w.hse if "/hse/" in str(upload["url"]) else w.t.admin
    headers = {**upload["headers"], **colleague.headers}  # type: ignore[dict-item]
    assert client.post(**{**upload, "headers": headers}).status_code == 201  # type: ignore[arg-type]
