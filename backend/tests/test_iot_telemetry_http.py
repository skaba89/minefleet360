"""P04-A / P04-C : chaîne HTTP complète des passerelles IoT sur PostgreSQL réel.

Référentiel créé par les routes d'administration, jeton émis par l'API, mesures envoyées en HTTP,
observations relues par l'API utilisateur. Équipements et valeurs fictifs : aucune preuve matérielle.
"""

import logging
import socket
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier, Thread
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import ValidationError
from sqlalchemy import text

from app.cli import change_iot_entitlement
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot import telemetry_router, telemetry_service
from app.iot.tpms_request import MAX_TPMS_PAYLOAD_BYTES
from tests.conftest import API, Api, TenantFixture

URL = f"{API}/iot/telemetry/tpms"


@pytest.fixture(autouse=True)
def enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in {
        "iot_telemetry_enabled": True,
        "iot_review_min_pressure_kpa": 600.0,
        "iot_review_max_pressure_kpa": 1000.0,
        "iot_review_max_temperature_c": 100.0,
    }.items():
        monkeypatch.setattr(get_settings(), name, value)


@dataclass
class World:
    tenant: TenantFixture
    gateway_id: str
    sensor_id: str
    credential_id: str
    token: str


def _post(
    client: TestClient, path: str, headers: dict[str, str], body: dict[str, Any], code: int = 201
) -> Any:
    resp = client.post(f"{API}/iot{path}", headers=headers, json=body)
    assert resp.status_code == code, resp.text
    return resp.json()


def _gateway(client: TestClient, tenant: TenantFixture, name: str, kind: str = "PHYSICAL") -> tuple[str, str]:
    admin = tenant.admin.headers
    maker = _post(client, "/manufacturers", admin, {"name": f"OEM fictif {name}"})["manufacturer_id"]
    gateway = _post(
        client,
        "/gateways",
        admin,
        {
            "site_id": str(tenant.sites["S1"]),
            "manufacturer_id": maker,
            "external_id": name,
            "model": "Fictif",
            "source_kind": kind,
        },
    )["gateway_id"]
    sensor = _post(
        client,
        "/sensors",
        admin,
        {
            "gateway_id": gateway,
            "manufacturer_id": maker,
            "external_id": f"{name}-AV-G",
            "model": "Fictif",
            "sensor_kind": "TPMS",
        },
    )["sensor_id"]
    return gateway, sensor


@pytest.fixture
def world(client: TestClient, api: Api) -> World:
    tenant = api.tenant()
    assert change_iot_entitlement(tenant.tenant_id, True, "Qualification P04-A", True) == 0
    gateway, sensor = _gateway(client, tenant, "GW1")
    issued = _post(client, f"/gateways/{gateway}/credentials", tenant.admin.headers, {"expires_in_days": 30})
    return World(tenant, gateway, sensor, issued["credential_id"], issued["token"])


def _body(event: str = "evt-1", **overrides: Any) -> dict[str, Any]:
    return {
        "sensor_external_id": "GW1-AV-G",
        "external_event_id": event,
        "measured_at": datetime.now(UTC).isoformat(),
        "pressure": 750,
        "unit": "kPa",
        **overrides,
    }


def _send(client: TestClient, token: str | None, body: Any, **headers: str) -> Response:
    auth = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post(URL, headers={**auth, **headers}, json=body)


def _rows(tenant_id: UUID, table: str = "iot_wheel_measurement") -> int:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return int(db.scalar(text(f"SELECT count(*) FROM {table}")) or 0)  # noqa: S608


def _code(resp: Response) -> tuple[int, str]:
    return resp.status_code, resp.json()["code"]


def test_full_chain_from_http_measurement_to_user_visible_review(client: TestClient, world: World) -> None:
    low = _send(client, world.token, _body(pressure=5, unit="bar"))
    assert low.status_code == 200, low.text
    assert low.json()["status"] == "ACCEPTED"
    # L'équipement ne reçoit ni observation ni seuil.
    assert set(low.json()) == {"status", "measurement_id"}
    assert _send(client, world.token, _body("evt-2")).json()["status"] == "ACCEPTED"
    period = {
        "start": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        "end": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }
    base = f"{API}/iot/sensors/{world.sensor_id}"
    history = client.get(f"{base}/history", headers=world.tenant.admin.headers, params=period)
    assert history.status_code == 200, history.text
    assert sorted(point["pressure_kpa"] for point in history.json()) == [500, 750]
    reviews = client.get(f"{base}/reviews", headers=world.tenant.admin.headers, params=period).json()
    assert [(r["review_code"], r["measurement_id"]) for r in reviews] == [
        ("LOW_PRESSURE", low.json()["measurement_id"])
    ]


def test_replay_after_lost_response_is_safe_and_divergence_is_refused(
    client: TestClient, world: World
) -> None:
    body = _body(pressure=500)
    first, replay = _send(client, world.token, body), _send(client, world.token, body)
    assert (first.json()["status"], replay.json()["status"]) == ("ACCEPTED", "REPLAYED")
    assert first.json()["measurement_id"] == replay.json()["measurement_id"]
    assert _code(_send(client, world.token, {**body, "pressure": 501})) == (409, "CONFLICT")
    assert _rows(world.tenant.tenant_id) == 1
    assert _rows(world.tenant.tenant_id, "iot_wheel_review_event") == 1


def test_concurrent_identical_requests_store_one_measurement(client: TestClient, world: World) -> None:
    body, barrier = _body(pressure=500), Barrier(4)

    def send(_: int) -> Response:
        barrier.wait(10)
        return _send(client, world.token, body)

    with ThreadPoolExecutor(4) as pool:
        responses = list(pool.map(send, range(4)))
    assert [r.status_code for r in responses] == [200] * 4, [r.text for r in responses]
    assert sorted(r.json()["status"] for r in responses) == ["ACCEPTED", "REPLAYED", "REPLAYED", "REPLAYED"]
    assert len({r.json()["measurement_id"] for r in responses}) == 1
    assert _rows(world.tenant.tenant_id) == 1
    assert _rows(world.tenant.tenant_id, "iot_wheel_review_event") == 1


def test_authentication_failures_are_indistinguishable(client: TestClient, api: Api, world: World) -> None:
    other = api.tenant()
    tenant, credential, secret = world.token.removeprefix("iot_").split(".")
    tokens = [
        None,
        "n-importe-quoi",
        world.token.removeprefix("iot_"),
        world.tenant.admin.headers["Authorization"].removeprefix("Bearer "),
        f"gps_{tenant}.{credential}.{secret}",
        f"iot_{tenant}.{credential}.{'A' * 43}",
        f"iot_{tenant}.{uuid4()}.{secret}",
        f"iot_{other.tenant_id}.{credential}.{secret}",
        f"iot_{uuid4()}.{credential}.{secret}",
    ]
    bodies = []
    for token in tokens:
        resp = _send(client, token, _body())
        assert _code(resp) == (401, "AUTH_REQUIRED"), resp.text
        bodies.append({k: v for k, v in resp.json().items() if k != "request_id"})
    assert all(body == bodies[0] for body in bodies)
    assert _rows(world.tenant.tenant_id) == 0


def test_machine_token_opens_no_user_route(client: TestClient, world: World) -> None:
    resp = client.get(f"{API}/iot/sensors", headers={"Authorization": f"Bearer {world.token}"})
    assert resp.status_code == 401


def test_sensor_is_resolved_only_inside_the_authenticated_gateway(
    client: TestClient, api: Api, world: World
) -> None:
    _gateway(client, world.tenant, "GW2")
    other = api.tenant()
    assert change_iot_entitlement(other.tenant_id, True, "Isolation P04-A", True) == 0
    _gateway(client, other, "GW9")
    answers = [
        _send(client, world.token, _body(sensor_external_id=name))
        for name in ("GW2-AV-G", "GW9-AV-G", "inexistant")
    ]
    for resp in answers:
        assert _code(resp) == (404, "NOT_FOUND")
    assert len({resp.json()["message_fr"] for resp in answers}) == 1
    assert _rows(world.tenant.tenant_id) == _rows(other.tenant_id) == 0


@pytest.mark.parametrize(
    "change",
    [
        {"pressure": "750"},
        {"pressure": True},
        {"pressure": -1},
        {"pressure": 100, "unit": "bar"},
        {"unit": "atm"},
        {"measured_at": "2026-12-13T10:00:00"},
        {"measured_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat()},
        {"measured_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat()},
        {"external_event_id": ""},
        {"sensor_external_id": ""},
        {"tenant_id": str(uuid4())},
        {"site_id": str(uuid4())},
        {"source_kind": "PHYSICAL"},
    ],
)
def test_invalid_messages_are_refused_without_echo_or_write(
    client: TestClient, world: World, change: dict[str, Any]
) -> None:
    resp = _send(client, world.token, _body("sentinelle-evt", **change))
    assert _code(resp) == (422, "VALIDATION_ERROR"), resp.text
    assert "sentinelle-evt" not in resp.text
    assert _rows(world.tenant.tenant_id) == 0


def test_transport_bounds(client: TestClient, world: World) -> None:
    auth = {"Authorization": f"Bearer {world.token}"}
    json_type = {**auth, "Content-Type": "application/json"}
    served = 0

    def endless() -> Iterator[bytes]:
        nonlocal served
        for _ in range(10_000):
            served += 1
            yield b" " * 1024

    for resp in (
        client.post(URL, headers=json_type, content=b"{" + b" " * MAX_TPMS_PAYLOAD_BYTES),
        client.post(URL, headers=json_type, content=endless()),
        client.post(URL, headers=json_type, content=b""),
        client.post(URL, headers=json_type, content=b"{"),
        client.post(URL, headers={**auth, "Content-Type": "text/plain"}, content=b"{}"),
        client.post(URL, headers=auth, json=_body(), params={"tenant_id": str(uuid4())}),
    ):
        assert _code(resp) == (422, "VALIDATION_ERROR"), resp.text
    assert _rows(world.tenant.tenant_id) == 0


def test_gateway_budget_counts_each_authenticated_message_once(client: TestClient, world: World) -> None:
    from app.iot import wheel_ingestion_service as ingestion

    for index in range(ingestion.GATEWAY_RATE_LIMIT):
        # Un message sur deux est invalide : il consomme le même budget.
        resp = _send(client, world.token, _body(f"evt-{index}", **({"unit": "atm"} if index % 2 else {})))
        assert resp.status_code == (422 if index % 2 else 200), (index, resp.text)
    for change in ({}, {"unit": "atm"}):
        blocked = _send(client, world.token, _body("evt-final", **change))
        assert _code(blocked) == (429, "RATE_LIMITED")
        assert blocked.headers["Retry-After"] == "60"
    assert _rows(world.tenant.tenant_id) == ingestion.GATEWAY_RATE_LIMIT // 2


def test_unauthenticated_flood_is_bounded_by_source(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(telemetry_service, "SOURCE_RATE_LIMIT", 3)
    for _ in range(3):
        assert _send(client, None, _body()).status_code == 401
    blocked = _send(client, None, _body())
    assert _code(blocked) == (429, "RATE_LIMITED")
    assert blocked.headers["Retry-After"] == "60"
    # La clé est propre à l'IoT : les traceurs GPS de la même adresse ne sont pas bloqués.
    assert client.post(f"{API}/gps/telemetry", json={}).status_code == 401


def test_disabled_route_is_absent_and_activation_requires_approved_limits(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "iot_telemetry_enabled", False)
    assert _code(_send(client, world.token, _body())) == (404, "NOT_FOUND")
    base: dict[str, Any] = {"jwt_secret": "x" * 48, "MF_APP_PASSWORD": "fictif", "env": "test"}
    assert Settings(**base).iot_telemetry_enabled is False
    limits = {
        "iot_review_min_pressure_kpa": 600,
        "iot_review_max_pressure_kpa": 1000,
        "iot_review_max_temperature_c": 100,
    }
    assert Settings(**base, **limits, iot_telemetry_enabled=True).iot_telemetry_enabled is True
    for bad in (
        {},
        {**limits, "iot_review_max_temperature_c": ""},
        {**limits, "iot_review_min_pressure_kpa": 1000},
        {**limits, "iot_review_max_pressure_kpa": float("nan")},
        {**limits, "iot_review_max_temperature_c": float("inf")},
    ):
        with pytest.raises(ValidationError):
            Settings(**base, **bad, iot_telemetry_enabled=True)


# --- Cycle de vie des identifiants (P04-C) ---------------------------------------------------------------


def _credentials_url(world: World, suffix: str = "") -> str:
    return f"{API}/iot/gateways/{world.gateway_id}/credentials{suffix}"


def test_rotation_overlap_then_immediate_revocation(client: TestClient, world: World) -> None:
    admin = world.tenant.admin.headers
    second = client.post(_credentials_url(world), headers=admin, json={"expires_in_days": 30}).json()
    for index, token in enumerate((world.token, second["token"])):
        assert _send(client, token, _body(f"evt-{index}")).status_code == 200
    # Un troisième identifiant utilisable est refusé ; la révocation libère la place.
    assert _code(client.post(_credentials_url(world), headers=admin, json={"expires_in_days": 30})) == (
        409,
        "CONFLICT",
    )
    revoke = _credentials_url(world, f"/{world.credential_id}/revoke")
    assert [client.post(revoke, headers=admin).status_code for _ in range(2)] == [204, 204]
    assert _code(_send(client, world.token, _body("evt-3"))) == (401, "AUTH_REQUIRED")
    assert _send(client, second["token"], _body("evt-4")).status_code == 200
    listed = {row["credential_id"]: row for row in client.get(_credentials_url(world), headers=admin).json()}
    assert listed[world.credential_id]["status"] == "REVOKED"
    assert listed[world.credential_id]["revoked_at"]
    assert listed[second["credential_id"]]["status"] == "USABLE"
    assert client.post(_credentials_url(world), headers=admin, json={"expires_in_days": 1}).status_code == 201
    for action, total in (("iot.credential.issue", 3), ("iot.credential.revoke", 1)):
        events = client.get(f"{API}/audit-events", headers=admin, params={"action": action}).json()
        assert events["total"] == total, action


def test_secret_is_returned_once_and_never_stored_listed_audited_or_logged(
    client: TestClient, world: World, caplog: pytest.LogCaptureFixture
) -> None:
    admin = world.tenant.admin.headers
    with caplog.at_level(logging.DEBUG):
        issued = client.post(_credentials_url(world), headers=admin, json={"expires_in_days": 30})
        assert _send(client, issued.json()["token"], _body()).status_code == 200
    assert issued.headers["Cache-Control"] == "no-store"
    secret = issued.json()["token"].split(".")[2]
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        # scalars() : la représentation d'une Row est tronquée et rendrait la preuve vide.
        rows = db.scalars(text("SELECT row_to_json(c)::text FROM iot_gateway_credential c")).all()
        verifiers = db.scalars(text("SELECT verifier FROM iot_gateway_credential")).all()
    stored = "\n".join(rows)
    assert len(verifiers) == 2 and all(verifier in stored for verifier in verifiers)
    listing = client.get(_credentials_url(world), headers=admin).text
    audit = client.get(f"{API}/audit-events", headers=admin, params={"page_size": 200}).text
    for output in (stored, listing, audit, caplog.text):
        assert secret not in output
    for output in (issued.text, listing, audit):
        assert all(verifier not in output for verifier in verifiers)


def test_concurrent_issue_never_exceeds_the_rotation_pair(client: TestClient, world: World) -> None:
    barrier = Barrier(4)

    def issue(_: int) -> int:
        barrier.wait(10)
        return client.post(
            _credentials_url(world), headers=world.tenant.admin.headers, json={"expires_in_days": 1}
        ).status_code

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(issue, range(4))) == [201, 409, 409, 409]


def test_credential_administration_scope(client: TestClient, api: Api, world: World) -> None:
    tenant, other = world.tenant, api.tenant()
    revoke = _credentials_url(world, f"/{world.credential_id}/revoke")
    remote = api.user(tenant, "OPS_MANAGER", "SITE", "S2").headers
    chief = api.user(tenant, "WORKSHOP_CHIEF", "SITE", "S1").headers
    for headers, code in ((remote, 404), (other.admin.headers, 404), (chief, 403)):
        assert client.get(_credentials_url(world), headers=headers).status_code == code
        issue = client.post(_credentials_url(world), headers=headers, json={"expires_in_days": 1})
        assert issue.status_code == code
        assert client.post(revoke, headers=headers).status_code == code
    # Un identifiant existant, adressé sous une autre passerelle, est introuvable.
    sibling, _ = _gateway(client, tenant, "GW2")
    crossed = f"{API}/iot/gateways/{sibling}/credentials/{world.credential_id}/revoke"
    assert client.post(crossed, headers=tenant.admin.headers).status_code == 404
    assert _send(client, world.token, _body()).status_code == 200
    # Coupure commerciale du provisionnement : plus d'émission, mais révocation toujours possible.
    assert change_iot_entitlement(tenant.tenant_id, False, "Fin de qualification", True) == 0
    refused = client.post(_credentials_url(world), headers=tenant.admin.headers, json={"expires_in_days": 1})
    assert refused.status_code == 403
    local = api.user(tenant, "OPS_MANAGER", "SITE", "S1").headers
    assert client.post(revoke, headers=local).status_code == 204


def test_simulated_gateway_and_unbounded_expiry_get_no_credential(client: TestClient, world: World) -> None:
    admin = world.tenant.admin.headers
    simulated, _ = _gateway(client, world.tenant, "SIM1", "SIMULATED")
    url = f"{API}/iot/gateways/{simulated}/credentials"
    assert _code(client.post(url, headers=admin, json={"expires_in_days": 1})) == (409, "CONFLICT")
    for days in (0, 366, "30", None):
        resp = client.post(_credentials_url(world), headers=admin, json={"expires_in_days": days})
        assert _code(resp) == (422, "VALIDATION_ERROR")


def test_openapi_documents_the_machine_contract(client: TestClient) -> None:
    operation = client.app.openapi()["paths"][URL]["post"]  # type: ignore[attr-defined]
    schema = operation["requestBody"]["content"]["application/json"]["schema"]
    assert {"sensor_external_id", "external_event_id", "measured_at", "pressure", "unit"} <= set(
        schema["required"]
    )
    assert schema["additionalProperties"] is False


def test_real_socket_slow_and_endless_bodies_are_cut(
    client: TestClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Serveur uvicorn réel : TestClient ne reproduit ni l'attente ni la coupure d'un flux réseau."""
    monkeypatch.setattr(telemetry_router, "BODY_TIMEOUT_SECONDS", 1)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(client.app, log_level="warning", lifespan="off"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 10
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        head = (
            f"POST {URL} HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {world.token}\r\n"
            "Content-Type: application/json\r\nTransfer-Encoding: chunked\r\n\r\n"
        ).encode()
        chunk = b"400\r\n" + b" " * 1024 + b"\r\n"
        try:
            for body in (b"1\r\n{\r\n", chunk * 5):
                with socket.create_connection(("127.0.0.1", port), timeout=8) as peer:
                    peer.sendall(head + body)  # le flux n'est jamais terminé par le client
                    assert b" 422 " in peer.recv(4096).split(b"\r\n")[0]
            accepted = httpx.post(
                f"http://127.0.0.1:{port}{URL}",
                headers={"Authorization": f"Bearer {world.token}"},
                json=_body(),
                timeout=8,
            )
            assert accepted.json()["status"] == "ACCEPTED", accepted.text
        finally:
            server.should_exit = True
            thread.join(10)
    assert not thread.is_alive()
    assert _rows(world.tenant.tenant_id) == 1
