"""P04-B : associations capteur-roue dans le temps, transferts, courses et droits."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.cli import change_iot_entitlement
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_iot_registry import rejected
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_tyres import _act, _tyre

URL = f"{API}/iot/wheel-bindings"


def _ago(**delta: float) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


def _sensor(client: TestClient, w: World, site: str = "S1") -> str:  # noqa: F811
    admin = w.t.admin.headers
    assert change_iot_entitlement(w.t.tenant_id, True, "Essai fictif P04-B", True) == 0
    maker = client.post(
        f"{API}/iot/manufacturers", headers=admin, json={"name": f"OEM {uuid.uuid4().hex[:6]}"}
    ).json()["manufacturer_id"]
    common = {"manufacturer_id": maker, "model": "Fictif"}
    gateway = client.post(
        f"{API}/iot/gateways",
        headers=admin,
        json={
            **common,
            "site_id": str(w.t.sites[site]),
            "external_id": f"G-{uuid.uuid4().hex[:6]}",
            "source_kind": "SIMULATED",
        },
    )
    assert gateway.status_code == 201, gateway.text
    sensor = client.post(
        f"{API}/iot/sensors",
        headers=admin,
        json={
            **common,
            "gateway_id": gateway.json()["gateway_id"],
            "external_id": f"S-{uuid.uuid4().hex[:6]}",
            "sensor_kind": "TPMS",
        },
    )
    assert sensor.status_code == 201, sensor.text
    return str(sensor.json()["sensor_id"])


def _open(client: TestClient, w: World, sensor: str, vehicle: str, position: str = "AV-G", **extra: object):  # type: ignore[no-untyped-def]  # noqa: F811
    body = {
        "sensor_id": sensor,
        "vehicle_id": vehicle,
        "position_code": position,
        "valid_from": _ago(hours=2),
    }
    return client.post(URL, headers=w.ops.headers, json={**body, **extra})


def _close(client: TestClient, w: World, binding: dict, **extra: object):  # type: ignore[no-untyped-def,type-arg]  # noqa: F811
    body = {"valid_to": _ago(minutes=1), "reason": "SENSOR_REMOVED", **extra}
    return client.post(f"{URL}/{binding['binding_id']}/close", headers=w.ops.headers, json=body)


def _items(client: TestClient, w: World, **query: str) -> list[dict]:  # type: ignore[type-arg]  # noqa: F811
    response = client.get(URL, headers=w.ops.headers, params=query)
    assert response.status_code == 200, response.text
    return list(response.json()["items"])


def test_open_read_at_instant_and_close_once(client: TestClient, w: World) -> None:  # noqa: F811
    sensor, vehicle = _sensor(client, w), _vehicle(client, w)
    opened = _open(client, w, sensor, vehicle)
    assert opened.status_code == 201, opened.text
    binding = opened.json()
    assert binding["site_id"] == str(w.t.sites["S1"]) and binding["tyre_id"] is None
    assert binding["created_by"] == str(w.ops.user_id) and binding["valid_to"] is None
    end = _ago(hours=1)
    closed = _close(client, w, binding, valid_to=end)
    assert closed.status_code == 200, closed.text
    assert closed.json()["close_reason"] == "SENSOR_REMOVED" and closed.json()["closed_by"] == str(
        w.ops.user_id
    )
    # Intervalle semi-ouvert : valable au début, plus à l'instant de la dépose.
    assert len(_items(client, w, sensor_id=sensor, at=binding["valid_from"])) == 1
    assert _items(client, w, sensor_id=sensor, at=end) == []
    assert len(_items(client, w, vehicle_id=vehicle)) == 1
    again = _close(client, w, binding)
    assert (again.status_code, again.json()["code"]) == (409, "CONFLICT")


def test_dates_are_bounded(client: TestClient, w: World) -> None:  # noqa: F811
    sensor, vehicle = _sensor(client, w), _vehicle(client, w)
    for start in (_ago(hours=-1), _ago(days=8), "2026-12-01T00:00:00"):
        refused = _open(client, w, sensor, vehicle, valid_from=start)
        assert (refused.status_code, refused.json()["code"]) == (422, "VALIDATION_ERROR"), start
    binding = _open(client, w, sensor, vehicle).json()
    for end in (_ago(hours=-1), binding["valid_from"], _ago(hours=3)):
        assert _close(client, w, binding, valid_to=end).status_code == 422, end
    # Les motifs posés par l'application ne peuvent pas être saisis.
    assert _close(client, w, binding, reason="REPLACED").status_code == 422


def test_overlap_is_refused_and_replacement_is_atomic(client: TestClient, w: World) -> None:  # noqa: F811
    first, second, other = (_sensor(client, w) for _ in range(3))
    vehicle = _vehicle(client, w)
    old = _open(client, w, first, vehicle, valid_from=_ago(hours=5)).json()
    untouched = _open(client, w, other, vehicle, "AV-D", valid_from=_ago(hours=5)).json()
    for sensor, position in ((second, "AV-G"), (first, "AR-G")):
        refused = _open(client, w, sensor, vehicle, position)
        assert (refused.status_code, refused.json()["code"]) == (409, "CONFLICT")
    start = _ago(hours=1)
    new = _open(client, w, second, vehicle, valid_from=start, replace=True)
    assert new.status_code == 201, new.text
    rows = {row["binding_id"]: row for row in _items(client, w, vehicle_id=vehicle)}
    assert rows[old["binding_id"]]["close_reason"] == "REPLACED"
    assert rows[old["binding_id"]]["valid_to"] == new.json()["valid_from"]
    # Aucun pneu suivi ici : l'autre roue du même engin ne doit pas être touchée.
    assert rows[untouched["binding_id"]]["valid_to"] is None
    # Remplacer avant le début de l'association en cours réécrirait le passé.
    assert _open(client, w, first, vehicle, valid_from=_ago(hours=3), replace=True).status_code == 409
    assert len(_items(client, w, vehicle_id=vehicle)) == 3


def test_vehicle_moves_only_after_closure_and_history_keeps_its_site(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    sensor, vehicle = _sensor(client, w), _vehicle(client, w)
    binding = _open(client, w, sensor, vehicle).json()
    url = f"{API}/vehicles/{vehicle}"

    def move():  # type: ignore[no-untyped-def]
        etag = client.get(url, headers=w.t.admin.headers).headers["ETag"]
        return client.patch(
            url, headers={**w.t.admin.headers, "If-Match": etag}, json={"site_id": str(w.t.sites["S2"])}
        )

    refused = move()
    assert (refused.status_code, refused.json()["code"]) == (409, "WHEEL_BINDING_OPEN")
    assert _close(client, w, binding).status_code == 200
    moved = move()
    assert moved.status_code == 200, moved.text
    past = _items(client, w, sensor_id=sensor)[0]
    assert past["site_id"] == str(w.t.sites["S1"])
    # Lisible par un responsable du seul site d'origine, qui ne voit plus l'engin lui-même.
    local = api.user(w.t, "OPS_MANAGER", "SITE", "S1")
    assert client.get(url, headers=local.headers).status_code == 404
    seen = client.get(URL, headers=local.headers, params={"sensor_id": sensor}).json()["items"]
    assert seen[0]["vehicle_fleet_number"] == moved.json()["fleet_number"]
    # Le capteur est resté sur S1 : il ne peut plus être posé sur cet engin.
    elsewhere = _open(client, w, sensor, vehicle, valid_from=_ago(seconds=1))
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (422, "REFERENCE_NOT_FOUND")


def test_tyre_is_derived_and_dismounting_closes_the_binding(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    sensor, vehicle = _sensor(client, w), _vehicle(client, w)
    tyre = _tyre(client, chief.headers, w.t.sites["S1"]).json()
    mounted = _act(
        client, tyre, "mount", chief.headers, vehicle_id=vehicle, position_code="AV-G", odometer_km="10"
    ).json()
    # Pose antérieure au montage du pneu : l'association mentirait sur le pneu.
    assert _open(client, w, sensor, vehicle).status_code == 409
    binding = _open(client, w, sensor, vehicle, valid_from=datetime.now(UTC).isoformat()).json()
    assert binding["tyre_id"] == tyre["tyre_id"]
    stale = _act(client, tyre, "dismount", chief.headers, reason_code="WEAR", odometer_km="20")
    assert stale.status_code != 200
    assert _items(client, w, sensor_id=sensor)[0]["valid_to"] is None
    done = _act(client, mounted, "dismount", chief.headers, reason_code="WEAR", odometer_km="20")
    assert done.status_code == 200, done.text
    closed = _items(client, w, sensor_id=sensor)[0]
    assert closed["close_reason"] == "TYRE_DISMOUNTED" and closed["closed_by"] == str(chief.user_id)


def test_concurrent_openings_keep_one_binding(client: TestClient, w: World) -> None:  # noqa: F811
    sensors, vehicle = [_sensor(client, w), _sensor(client, w)], _vehicle(client, w)
    barrier = Barrier(2)

    def submit(sensor: str) -> int:
        barrier.wait(timeout=10)
        return int(_open(client, w, sensor, vehicle).status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, sensors)) == [201, 409]
    assert len(_items(client, w, vehicle_id=vehicle)) == 1


def test_concurrent_closures_keep_the_first(client: TestClient, w: World) -> None:  # noqa: F811
    binding = _open(client, w, _sensor(client, w), _vehicle(client, w)).json()
    barrier = Barrier(2)

    def submit(reason: str) -> int:
        barrier.wait(timeout=10)
        return int(_close(client, w, binding, reason=reason).status_code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, ("SENSOR_FAILED", "OTHER"))) == [200, 409]


def test_scope_and_permissions(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    sensor, vehicle = _sensor(client, w), _vehicle(client, w)
    binding = _open(client, w, sensor, vehicle).json()
    mechanic = api.user(w.t, "MECHANIC")
    away = api.user(w.t, "OPS_MANAGER", "SITE", "S2")
    stranger = api.tenant().admin
    body = {"valid_to": _ago(minutes=1), "reason": "OTHER"}
    close = f"{URL}/{binding['binding_id']}/close"
    assert client.get(URL, headers=mechanic.headers).json()["total"] == 1
    assert client.post(close, headers=mechanic.headers, json=body).status_code == 403
    for outsider in (away, stranger):
        assert client.get(URL, headers=outsider.headers).json()["total"] == 0
        assert client.post(close, headers=outsider.headers, json=body).status_code == 404
    create = {
        "sensor_id": sensor,
        "vehicle_id": vehicle,
        "position_code": "AV-D",
        "valid_from": _ago(hours=1),
    }
    assert client.post(URL, headers=away.headers, json=create).json()["code"] == "REFERENCE_NOT_FOUND"


def test_revoked_provisioning_stops_openings_but_not_closures(client: TestClient, w: World) -> None:  # noqa: F811
    first, second, vehicle = _sensor(client, w), _sensor(client, w), _vehicle(client, w)
    binding = _open(client, w, first, vehicle).json()
    assert change_iot_entitlement(w.t.tenant_id, False, "Arrêt fictif", True) == 0
    assert _open(client, w, second, vehicle, "AV-D").status_code == 403
    assert _close(client, w, binding).status_code == 200


def test_audit_records_opening_and_closure(client: TestClient, w: World) -> None:  # noqa: F811
    binding = _open(client, w, _sensor(client, w), _vehicle(client, w)).json()
    _close(client, w, binding)
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        actions = db.scalars(
            text("SELECT action FROM audit_event WHERE entity_id = :id ORDER BY action"),
            {"id": binding["binding_id"]},
        ).all()
    assert actions == ["iot.binding.close", "iot.binding.open"]


def test_database_refuses_rewrites_even_for_the_owner(client: TestClient, w: World) -> None:  # noqa: F811
    binding = _open(client, w, _sensor(client, w), _vehicle(client, w)).json()
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    try:
        with engine.connect() as conn:
            conn.execute(text("ALTER TABLE iot_wheel_binding NO FORCE ROW LEVEL SECURITY"))
            key = {"id": binding["binding_id"]}
            for statement in (
                "UPDATE iot_wheel_binding SET position_code = 'AR-D' WHERE binding_id = :id",
                "UPDATE iot_wheel_binding SET valid_from = '2026-01-01Z' WHERE binding_id = :id",
                "DELETE FROM iot_wheel_binding WHERE binding_id = :id",
            ):
                with rejected(conn, "MF001"):
                    conn.execute(text(statement), key)
            conn.rollback()
    finally:
        engine.dispose()


def test_migration_round_trip_and_production_refusal(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sensor = _sensor(client, w)
    binding = _open(client, w, sensor, _vehicle(client, w)).json()
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0106")
    assert _items(client, w, sensor_id=sensor) == [binding]
    command.downgrade(_alembic_config(), "0106")
    command.upgrade(_alembic_config(), "head")
    kept = _items(client, w, sensor_id=sensor)[0]
    assert (kept["binding_id"], kept["valid_from"]) == (binding["binding_id"], binding["valid_from"])
    assert _close(client, w, binding).status_code == 200
