"""P04-C : sécurité de la chaîne d'ingestion machine IoT sur PostgreSQL réel.

Passerelles, capteurs et valeurs sont fictifs ; aucune mesure n'est physique et aucun
matériel n'est qualifié ici. Les secrets sont générés à l'exécution et jamais affichés.
"""

import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import new_session
from app.core.errors import AppError
from app.core.tenancy import set_tenant_context
from app.iot.machine_auth import authenticate_gateway
from app.iot.machine_credentials import issue_machine_credential
from app.iot.measurements import WheelMeasurement
from app.iot.models import (
    IoTGateway,
    IoTGatewayCredential,
    IoTManufacturer,
    IoTSensor,
    IoTWheelMeasurement,
)
from app.iot.wheel_ingestion_service import ingest_wheel_event
from tests.conftest import API, Api, TenantFixture
from tests.test_iot_registry import rejected

POLICY = {"future_tolerance": timedelta(seconds=30), "maximum_age": timedelta(hours=1)}


@dataclass
class World:
    tenant: TenantFixture
    gateway_id: UUID
    sensor_id: UUID
    credential_id: UUID
    secret: str
    now: datetime


def _world(
    api: Api,
    *,
    gateway_status: str = "REGISTERED",
    sensor_status: str = "REGISTERED",
    tenant: TenantFixture | None = None,
) -> World:
    """Référentiel fictif validé (commit) pour les scénarios multi-sessions."""
    tenant = tenant or api.tenant()
    now = datetime.now(UTC)
    secret, verifier = issue_machine_credential()
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name=f"P04C OEM {now.timestamp()}")
        db.add(manufacturer)
        db.flush()
        gateway = IoTGateway(
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            manufacturer_id=manufacturer.manufacturer_id,
            external_id=f"p04c-gw-{now.timestamp()}",
            model="Fictif",
            source_kind="PHYSICAL",
            status=gateway_status,
        )
        db.add(gateway)
        db.flush()
        sensor = IoTSensor(
            tenant_id=tenant.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=gateway.site_id,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id=f"p04c-sensor-{now.timestamp()}",
            model="Fictif",
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            status=sensor_status,
        )
        credential = IoTGatewayCredential(
            tenant_id=tenant.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=gateway.site_id,
            source_kind="PHYSICAL",
            verifier=verifier,
            created_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
        )
        db.add_all([sensor, credential])
        db.flush()
        world = World(tenant, gateway.gateway_id, sensor.sensor_id, credential.credential_id, secret, now)
        db.commit()
    return world


def _event(world: World, event_id: str = "evt-1", pressure: float = 750.0) -> WheelMeasurement:
    return WheelMeasurement(
        external_event_id=event_id, measured_at=world.now, sensor_kind="TPMS", pressure_kpa=pressure
    )


def _ingest(db: Session, world: World, measurement: WheelMeasurement, **overrides: Any) -> Any:
    set_tenant_context(db, world.tenant.tenant_id)
    args: dict[str, Any] = {
        "tenant_id": world.tenant.tenant_id,
        "credential_id": world.credential_id,
        "secret": world.secret,
        "sensor_id": world.sensor_id,
        "measurement": measurement,
        "received_at": world.now,
        **POLICY,
    }
    args.update(overrides)
    return ingest_wheel_event(db, **args)


def _count(tenant_id: UUID) -> int:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return int(db.scalar(text("SELECT count(*) FROM iot_wheel_measurement")) or 0)


def _authenticate(db: Session, world: World, **overrides: Any) -> IoTGateway | None:
    set_tenant_context(db, overrides.get("tenant_id", world.tenant.tenant_id))
    args: dict[str, Any] = {
        "tenant_id": world.tenant.tenant_id,
        "credential_id": world.credential_id,
        "secret": world.secret,
        "now": world.now,
        **overrides,
    }
    return authenticate_gateway(db, **args)


def _revoke(tenant_id: UUID, credential_id: UUID) -> None:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        db.execute(
            text("INSERT INTO iot_credential_revocation (tenant_id, credential_id) VALUES (:t, :c)"),
            {"t": tenant_id, "c": credential_id},
        )
        db.commit()


@contextmanager
def _captured_sql(db: Session) -> Iterator[list[str]]:
    statements: list[str] = []

    def capture(_conn: Any, _cursor: Any, statement: str, parameters: Any, *_: Any) -> None:
        statements.append(f"{statement} {parameters!r}")

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", capture)


# --- 1. Identifiants machine -------------------------------------------------------------


def test_secret_never_reaches_database_logs_or_stored_rows(
    api: Api, caplog: pytest.LogCaptureFixture
) -> None:
    world = _world(api)
    wrong, _ = issue_machine_credential()
    caplog.set_level(logging.DEBUG)
    with new_session() as db, _captured_sql(db) as statements:
        assert _authenticate(db, world) is not None
        assert _authenticate(db, world, secret=wrong) is None
        assert _ingest(db, world, _event(world))[0] == "NEW"
        assert _ingest(db, world, _event(world), secret=wrong) is None
        db.commit()
    assert statements, "les requêtes SQL doivent avoir été capturées"
    for secret in (world.secret, wrong):
        assert all(secret not in statement for statement in statements)
        assert secret not in caplog.text
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        row = db.execute(
            text("SELECT row_to_json(c)::text FROM iot_gateway_credential c WHERE credential_id = :c"),
            {"c": world.credential_id},
        ).scalar_one()
        stored = db.execute(text("SELECT row_to_json(m)::text FROM iot_wheel_measurement m")).scalar_one()
    assert world.secret not in row and world.secret not in stored


def test_rotation_overlap_then_immediate_revocation(api: Api) -> None:
    """Rotation = émission d'un second identifiant puis révocation de l'ancien.

    Les deux identifiants restent valides jusqu'à la révocation explicite (fenêtre de
    recouvrement choisie par l'exploitant, bornée par expires_at) ; la révocation est
    immédiate, dans la transaction et pour les sessions suivantes.
    """
    world = _world(api)
    new_secret, new_verifier = issue_machine_credential()
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        rotated = IoTGatewayCredential(
            tenant_id=world.tenant.tenant_id,
            gateway_id=world.gateway_id,
            site_id=world.tenant.sites["S1"],
            source_kind="PHYSICAL",
            verifier=new_verifier,
            created_at=world.now - timedelta(minutes=1),
            expires_at=world.now + timedelta(hours=1),
        )
        db.add(rotated)
        db.flush()
        new_id = rotated.credential_id
        db.commit()
    new_world = World(world.tenant, world.gateway_id, world.sensor_id, new_id, new_secret, world.now)
    with new_session() as db:
        assert _authenticate(db, world) is not None
        assert _authenticate(db, new_world) is not None
        # Le secret de l'un ne fonctionne jamais avec l'identifiant de l'autre.
        assert _authenticate(db, world, secret=new_secret) is None
        assert _authenticate(db, new_world, secret=world.secret) is None
        db.execute(
            text("INSERT INTO iot_credential_revocation (tenant_id, credential_id) VALUES (:t, :c)"),
            {"t": world.tenant.tenant_id, "c": world.credential_id},
        )
        assert _authenticate(db, world) is None
        assert _ingest(db, world, _event(world)) is None
        assert _ingest(db, new_world, _event(world))[0] == "NEW"
        db.commit()
    with new_session() as db:
        assert _authenticate(db, world) is None
        assert _authenticate(db, new_world) is not None
    assert _count(world.tenant.tenant_id) == 1


def test_not_yet_valid_expired_and_retired_credentials_are_refused(api: Api) -> None:
    world = _world(api)
    with new_session() as db:
        assert _authenticate(db, world, now=world.now - timedelta(minutes=6)) is None
        assert _authenticate(db, world, now=world.now + timedelta(hours=1)) is None
        assert _authenticate(db, world, now=world.now.replace(tzinfo=None)) is None
        assert _ingest(db, world, _event(world), received_at=world.now + timedelta(hours=2)) is None
    for retired in (_world(api, gateway_status="RETIRED"), _world(api, sensor_status="RETIRED")):
        with new_session() as db:
            assert _ingest(db, retired, _event(retired)) is None
        assert _count(retired.tenant.tenant_id) == 0


def test_credential_of_another_tenant_or_gateway_is_refused(api: Api) -> None:
    first = _world(api)
    second = _world(api)
    sibling = _world(api, tenant=first.tenant)
    with new_session() as db:
        # Identifiant et secret valides du tenant B présentés dans le contexte du tenant A.
        assert _authenticate(db, first, credential_id=second.credential_id, secret=second.secret) is None
        assert (
            _ingest(db, first, _event(first), credential_id=second.credential_id, secret=second.secret)
            is None
        )
        # Passerelle sœur du même tenant : son identifiant ne publie pas
        # pour le capteur d'une autre passerelle.
        assert (
            _ingest(db, first, _event(first), credential_id=sibling.credential_id, secret=sibling.secret)
            is None
        )
        # Capteur d'un autre tenant avec un identifiant valide du tenant A.
        assert _ingest(db, first, _event(first), sensor_id=second.sensor_id) is None
        db.commit()
    assert _count(first.tenant.tenant_id) == 0
    assert _count(second.tenant.tenant_id) == 0


def _etag(client: TestClient, url: str, headers: dict[str, str]) -> dict[str, str]:
    return {**headers, "If-Match": client.get(url, headers=headers).headers["ETag"]}


def test_suspended_tenant_cannot_ingest(client: TestClient, api: Api) -> None:
    world = _world(api)
    platform = api.platform()
    url = f"{API}/platform/tenants/{world.tenant.tenant_id}"
    response = client.post(f"{url}/suspend", headers=_etag(client, url, platform), json={"reason": "Fictif"})
    assert response.status_code == 200, response.text
    with new_session() as db:
        assert _authenticate(db, world) is None
        assert _ingest(db, world, _event(world)) is None
        db.commit()
    assert _count(world.tenant.tenant_id) == 0


def test_deactivated_site_cannot_ingest(client: TestClient, api: Api) -> None:
    world = _world(api)
    url = f"{API}/sites/{world.tenant.sites['S1']}"
    response = client.post(f"{url}/deactivate", headers=_etag(client, url, world.tenant.admin.headers))
    assert response.status_code == 200, response.text
    with new_session() as db:
        assert _authenticate(db, world) is None
        assert _ingest(db, world, _event(world)) is None
        db.commit()
    assert _count(world.tenant.tenant_id) == 0


# --- 2. Limitation de débit --------------------------------------------------------------


def test_ingestion_is_rate_limited_per_credential(client: TestClient, api: Api) -> None:
    from app.iot.wheel_ingestion_service import GATEWAY_RATE_LIMIT

    world = _world(api)
    other = _world(api)
    wrong, _ = issue_machine_credential()
    with new_session() as db:
        # Les échecs d'authentification ne consomment pas le budget d'un identifiant légitime.
        for _ in range(3):
            assert _ingest(db, world, _event(world), secret=wrong) is None
        for index in range(GATEWAY_RATE_LIMIT):
            assert _ingest(db, world, _event(world, f"evt-{index}"))[0] == "NEW"
        with pytest.raises(AppError) as error:
            _ingest(db, world, _event(world, "evt-over"))
        # Un autre identifiant n'est pas affecté.
        assert _ingest(db, other, _event(other))[0] == "NEW"
        db.commit()
    assert (error.value.code, error.value.status) == ("RATE_LIMITED", 429)
    assert error.value.headers == {"Retry-After": "60"}
    assert _count(world.tenant.tenant_id) == GATEWAY_RATE_LIMIT


# --- 3. Déduplication, rejeu, fenêtre temporelle ------------------------------------------


def test_replay_returns_existing_row_and_conflict_preserves_first(api: Api) -> None:
    world = _world(api)
    with new_session() as db:
        decision, stored_id = _ingest(db, world, _event(world))
        assert decision == "NEW"
        db.commit()
    with new_session() as db:
        assert _ingest(db, world, _event(world)) == ("REPLAY", stored_id)
        assert _ingest(db, world, _event(world, pressure=900.0)) == ("CONFLICT", stored_id)
        db.commit()
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        rows = db.scalars(select(IoTWheelMeasurement)).all()
    assert [(row.measurement_id, row.pressure_kpa) for row in rows] == [(stored_id, 750.0)]


@pytest.mark.parametrize(
    "measured_at_shift", [timedelta(hours=1, seconds=1), timedelta(seconds=-31), timedelta(days=-3650)]
)
def test_stale_or_future_event_is_refused_without_write(api: Api, measured_at_shift: timedelta) -> None:
    world = _world(api)
    measurement = _event(world).model_copy(update={"measured_at": world.now - measured_at_shift})
    with new_session() as db:
        with pytest.raises(ValueError):
            _ingest(db, world, measurement)
        db.commit()
    assert _count(world.tenant.tenant_id) == 0


def _race(world: World, measurements: tuple[WheelMeasurement, WheelMeasurement]) -> list[Any]:
    barrier = Barrier(2)

    def submit(measurement: WheelMeasurement) -> Any:
        with new_session() as db:
            barrier.wait(timeout=10)
            result = _ingest(db, world, measurement)
            db.commit()
            return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, measurements))


def test_concurrent_identical_replay_stores_a_single_measurement(api: Api) -> None:
    world = _world(api)
    results = _race(world, (_event(world), _event(world)))
    assert sorted(decision for decision, _ in results) == ["NEW", "REPLAY"]
    assert results[0][1] == results[1][1]
    assert _count(world.tenant.tenant_id) == 1


def test_concurrent_conflicting_replay_keeps_the_first_measurement(api: Api) -> None:
    world = _world(api)
    results = _race(world, (_event(world, pressure=750.0), _event(world, pressure=900.0)))
    assert sorted(decision for decision, _ in results) == ["CONFLICT", "NEW"]
    assert results[0][1] == results[1][1]
    winner = next(index for index, (decision, _) in enumerate(results) if decision == "NEW")
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        stored = db.scalars(select(IoTWheelMeasurement)).one()
    assert stored.pressure_kpa == (750.0, 900.0)[winner]


# --- 5. Provenance -------------------------------------------------------------------------


def test_simulated_source_can_never_produce_a_physical_measurement(api: Api) -> None:
    tenant = api.tenant()
    engine = create_engine(get_settings().database_url(), hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.tenant_id)})
            manufacturer_id = conn.execute(
                text(
                    "INSERT INTO iot_manufacturer (tenant_id, name) VALUES (:t, 'P04C sim') "
                    "RETURNING manufacturer_id"
                ),
                {"t": tenant.tenant_id},
            ).scalar_one()
            scope = {"t": tenant.tenant_id, "site": tenant.sites["S1"], "m": manufacturer_id}
            gateway = conn.execute(
                text(
                    "INSERT INTO iot_gateway (tenant_id, site_id, manufacturer_id, external_id, model, "
                    "source_kind) VALUES (:t, :site, :m, 'sim-gw', 'Fictif', 'SIMULATED') "
                    "RETURNING gateway_id"
                ),
                scope,
            ).scalar_one()
            sensor_sql = text(
                "INSERT INTO iot_sensor (tenant_id, site_id, gateway_id, manufacturer_id, external_id, "
                "model, source_kind, sensor_kind) "
                "VALUES (:t, :site, :g, :m, :ext, 'Fictif', :source, 'TPMS') RETURNING sensor_id"
            )
            sensor = conn.execute(sensor_sql, {**scope, "g": gateway, "ext": "sim-s", "source": "SIMULATED"})
            sensor_id = sensor.scalar_one()
            # Un capteur PHYSICAL ne peut pas être rattaché à une passerelle simulée.
            with rejected(conn, "23503"):
                conn.execute(sensor_sql, {**scope, "g": gateway, "ext": "phys-s", "source": "PHYSICAL"})
            # Aucun identifiant machine ne peut être émis pour une source simulée.
            credential_sql = text(
                "INSERT INTO iot_gateway_credential (tenant_id, gateway_id, site_id, source_kind, verifier, "
                "expires_at) VALUES (:t, :g, :site, :source, :v, now() + interval '1 hour')"
            )
            with rejected(conn, "23514"):
                conn.execute(credential_sql, {**scope, "g": gateway, "source": "SIMULATED", "v": "d" * 64})
            with rejected(conn, "23503"):
                conn.execute(credential_sql, {**scope, "g": gateway, "source": "PHYSICAL", "v": "e" * 64})
            # Une mesure d'un capteur simulé ne peut pas être marquée PHYSICAL, même en SQL direct.
            measurement_sql = text(
                "INSERT INTO iot_wheel_measurement (tenant_id, sensor_id, site_id, source_kind, sensor_kind, "
                "external_event_id, digest, measured_at, received_at, pressure_kpa) "
                "VALUES (:t, :s, :site, :source, 'TPMS', :evt, :d, now(), now(), 750)"
            )
            with rejected(conn, "23503"):
                conn.execute(
                    measurement_sql,
                    {**scope, "s": sensor_id, "source": "PHYSICAL", "evt": "x", "d": "f" * 64},
                )
            conn.execute(
                measurement_sql, {**scope, "s": sensor_id, "source": "SIMULATED", "evt": "y", "d": "f" * 64}
            )
            kinds = conn.execute(
                text("SELECT array_agg(source_kind) FROM iot_wheel_measurement")
            ).scalar_one()
            assert kinds == ["SIMULATED"]
    finally:
        engine.dispose()


def test_authentication_only_accepts_physical_registered_gateways(api: Api) -> None:
    world = _world(api)
    with new_session() as db:
        gateway = _authenticate(db, world)
        assert gateway is not None
        assert (gateway.source_kind, gateway.status) == ("PHYSICAL", "REGISTERED")
        decision, stored_id = _ingest(db, world, _event(world))
        stored = db.scalar(select(IoTWheelMeasurement).where(IoTWheelMeasurement.measurement_id == stored_id))
        assert decision == "NEW" and stored is not None and stored.source_kind == "PHYSICAL"
        db.rollback()
