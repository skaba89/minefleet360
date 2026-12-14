"""Passerelle IA (P06-D) : coupée par défaut, pannes sans effet sur l'utilisateur, aucune donnée identifiante.

Un serveur HTTP local tient le rôle de la passerelle : ces essais ne prouvent aucun échange réel avec elle.
"""

import json
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core import ai_gateway
from app.core.ai_gateway import Breaker, GatewayUnavailable, complete
from app.core.config import Settings, get_settings
from app.core.db import get_engine
from app.data_quality.summary import is_faithful
from tests.conftest import API, Api
from tests.test_data_quality import _vehicle

KEY = "cle-fictive-de-test-0123456789abcdef"
URL = f"{API}/data-quality/summary"
GOOD = {"model": "modele-fictif", "text": "Un engin est à revoir.", "request_id": "r1", "usage": {}}


class Stub:
    def __init__(self) -> None:
        self.status, self.body, self.headers = 200, json.dumps(GOOD).encode(), {}  # type: ignore[var-annotated]
        self.delay = 0.0
        self.calls: list[tuple[str, str | None, dict[str, Any]]] = []
        self.on_call: Callable[[], None] = lambda: None
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                stub.calls.append((self.path, self.headers["Authorization"], json.loads(raw)))
                stub.on_call()
                time.sleep(stub.delay)
                try:
                    self.send_response(stub.status)
                    for name, value in stub.headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Length", str(len(stub.body)))
                    self.end_headers()
                    self.wfile.write(stub.body)
                except OSError:
                    pass  # client parti après son délai

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[Stub]:
    monkeypatch.setattr(ai_gateway, "breaker", Breaker())
    server = Stub()
    yield server
    server.server.shutdown()
    server.server.server_close()


def _settings(url: str, **extra: object) -> Settings:
    values = {"ai_gateway_enabled": True, "ai_gateway_url": url, "ai_gateway_api_key": KEY, **extra}
    return Settings(**values)  # type: ignore[arg-type]


def _reason(settings: Settings) -> str:
    with pytest.raises(GatewayUnavailable) as caught:
        complete(settings, "constats")
    return caught.value.reason


def test_disabled_by_default_and_never_contacted(stub: Stub) -> None:
    assert Settings().ai_gateway_enabled is False
    assert _reason(_settings(stub.url, ai_gateway_enabled=False)) == "DISABLED"
    assert stub.calls == []


@pytest.mark.parametrize(
    "extra",
    [
        {"ai_gateway_url": ""},
        {"ai_gateway_url": "http://passerelle.exemple.com"},
        {"ai_gateway_url": "http://8.8.8.8:8000"},
        {"ai_gateway_url": "ftp://passerelle"},
        {"ai_gateway_url": "https://cle@passerelle.exemple.com"},
        {"ai_gateway_api_key": ""},
        {"ai_gateway_api_key": "courte"},
    ],
)
def test_unsafe_configuration_is_refused_at_startup(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _settings("http://passerelle:8000", **extra)


def test_request_follows_the_gateway_contract(stub: Stub) -> None:
    answer = complete(_settings(stub.url), "constats")
    assert (answer.text, answer.model) == ("Un engin est à revoir.", "modele-fictif")
    # La passerelle refuse tout champ inconnu : la société n'est jamais envoyée, elle est déduite de la clé.
    assert stub.calls == [("/v1/chat", f"Bearer {KEY}", {"prompt": "constats", "max_tokens": 256})]


@pytest.mark.parametrize(
    ("status", "body", "reason"),
    [
        (429, b'{"error":{"code":"quota_exceeded"}}', "BUSY"),
        (503, b'{"error":{"code":"model_unavailable"}}', "UNAVAILABLE"),
        (401, b"{}", "REFUSED"),
        (200, b"pas du json", "INVALID_RESPONSE"),
        (200, b"[]", "INVALID_RESPONSE"),
        (200, b'{"model":"m","text":"  "}', "INVALID_RESPONSE"),
        (200, b"x" * (ai_gateway.MAX_RESPONSE_BYTES + 1), "INVALID_RESPONSE"),
    ],
)
def test_each_failure_has_a_reason_and_is_not_retried(
    stub: Stub, status: int, body: bytes, reason: str
) -> None:
    stub.status, stub.body = status, body
    assert _reason(_settings(stub.url)) == reason
    assert len(stub.calls) == 1


def test_redirect_never_carries_the_key_elsewhere(stub: Stub) -> None:
    stub.status, stub.headers = 302, {"Location": f"{stub.url}/ailleurs"}
    assert _reason(_settings(stub.url)) == "REFUSED"
    assert [path for path, _, _ in stub.calls] == ["/v1/chat"]


def test_slow_gateway_is_abandoned(stub: Stub) -> None:
    stub.delay = 1.5
    started = time.monotonic()
    assert _reason(_settings(stub.url, ai_gateway_timeout_seconds=0.2)) == "UNAVAILABLE"
    assert time.monotonic() - started < 1.2


def test_breaker_opens_then_tries_again(stub: Stub, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = _settings(stub.url)
    stub.status = 503
    for _ in range(5):
        assert _reason(settings) == "UNAVAILABLE"
    assert len(stub.calls) == ai_gateway.FAILURE_THRESHOLD
    later = time.monotonic() + ai_gateway.COOLDOWN_S + 1
    monkeypatch.setattr(ai_gateway.time, "monotonic", lambda: later)
    stub.status = 200
    assert complete(settings, "constats").model == "modele-fictif"


def test_quota_does_not_open_the_breaker(stub: Stub) -> None:
    stub.status = 429
    for _ in range(5):
        assert _reason(_settings(stub.url)) == "BUSY"
    assert len(stub.calls) == 5


def test_only_one_call_at_a_time(stub: Stub) -> None:
    settings = _settings(stub.url)
    seen: list[str] = []
    stub.on_call = lambda: seen.append(_reason(settings))
    complete(settings, "constats")
    assert seen == ["BUSY"]


@pytest.mark.parametrize(
    ("text", "faithful"),
    [
        ("3 engins sur 1 200 sont à revoir.", True),
        ("3 engins sur 1200 sont à revoir.", True),
        ("25 % des engins sont à revoir.", False),
        ("4 engins sur 1200 sont à revoir.", False),
        ("3 engins sur 1200 sont à", False),
    ],
)
def test_invented_number_or_truncated_text_is_rejected(text: str, faithful: bool) -> None:
    assert is_faithful(text, "engins : 3 à revoir sur 1200") is faithful


def test_summary_is_computed_without_gateway(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1")
    body = client.get(URL, headers=t.admin.headers).json()
    assert (body["source"], body["fallback"], body["model"]) == ("RULES", "DISABLED", None)
    assert "Engins sans charge utile renseignée : 1 à revoir sur 1." in body["text"]
    assert "Contrôles non exécutés faute de droit : pesées saisies à la main." in body["text"]
    driver = api.user(t, "DRIVER", "SITE", "S1")
    assert client.get(URL, headers=driver.headers).status_code == 403


def test_summary_sends_totals_only_and_releases_the_database(
    client: TestClient, api: Api, stub: Stub
) -> None:
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    fleet_number = client.get(f"{API}/vehicles/{vehicle}", headers=t.admin.headers).json()["fleet_number"]
    held: list[int] = []
    stub.on_call = lambda: held.append(get_engine().pool.checkedout())  # type: ignore[attr-defined]
    client.app.dependency_overrides[get_settings] = lambda: _settings(stub.url)  # type: ignore[attr-defined]
    try:
        before = get_engine().pool.checkedout()  # type: ignore[attr-defined]
        body = client.get(URL, headers=t.admin.headers).json()
        stub.body = json.dumps({**GOOD, "text": "Il y a 99 engins à revoir."}).encode()
        invented = client.get(URL, headers=t.admin.headers).json()
    finally:
        client.app.dependency_overrides.pop(get_settings)  # type: ignore[attr-defined]
    assert (body["source"], body["text"], body["fallback"]) == ("AI", GOOD["text"], None)
    assert (invented["source"], invented["fallback"]) == ("RULES", "UNFAITHFUL")
    assert held == [before, before]
    prompt = stub.calls[0][2]["prompt"]
    assert "engins sans charge utile renseignée : 1 à revoir sur 1" in prompt
    for private in (fleet_number, vehicle, str(t.sites["S1"]), str(t.tenant_id)):
        assert private not in prompt
