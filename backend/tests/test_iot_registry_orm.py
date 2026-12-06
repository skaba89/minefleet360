"""Exercise ORM mappings against the migrated PostgreSQL schema."""

import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, Principal
from app.core.clock import FrozenClock
from app.core.db import new_session
from app.core.errors import AppError
from app.iot.history_access import authorized_wheel_history
from app.iot.measurement_ingestion import PreparedMeasurement
from app.iot.measurement_read import read_wheel_history
from app.iot.measurement_storage import store_measurement
from app.iot.models import IoTGateway, IoTManufacturer, IoTSensor, IoTWheelMeasurement
from app.iot.schemas import (
    GatewayCreate,
    GatewayOut,
    ManufacturerCreate,
    ManufacturerOut,
    SensorCreate,
    SensorOut,
)
from tests.conftest import Api


def test_registry_orm_roundtrip(api: Api) -> None:
    tenant = api.tenant()
    with new_session() as session:
        session.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.tenant_id)})
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name="Fictitious OEM")
        session.add(manufacturer)
        session.flush()
        gateway = IoTGateway(
            tenant_id=tenant.tenant_id,
            **GatewayCreate(
                site_id=tenant.sites["S1"],
                manufacturer_id=manufacturer.manufacturer_id,
                external_id="demo-gateway",
                model="Demo",
                source_kind="SIMULATED",
            ).model_dump(),
        )
        session.add(gateway)
        session.flush()
        sensor = IoTSensor(
            tenant_id=tenant.tenant_id,
            site_id=gateway.site_id,
            source_kind=gateway.source_kind,
            **SensorCreate(
                gateway_id=gateway.gateway_id,
                manufacturer_id=manufacturer.manufacturer_id,
                external_id="demo-sensor",
                model="Demo",
                sensor_kind="TPMS",
            ).model_dump(),
        )
        session.add(sensor)
        session.flush()
        assert ManufacturerOut.model_validate(manufacturer).name == "Fictitious OEM"
        assert GatewayOut.model_validate(gateway).status == "REGISTERED"
        assert SensorOut.model_validate(sensor).source_kind == "SIMULATED"
        assert session.scalar(select(IoTSensor).where(IoTSensor.sensor_id == sensor.sensor_id)) is sensor
        instant = datetime(2026, 12, 5, tzinfo=UTC)
        measurement = IoTWheelMeasurement(
            tenant_id=tenant.tenant_id,
            sensor_id=sensor.sensor_id,
            site_id=sensor.site_id,
            source_kind=sensor.source_kind,
            sensor_kind=sensor.sensor_kind,
            external_event_id="orm-event-1",
            digest="a" * 64,
            measured_at=instant,
            received_at=instant,
            pressure_kpa=800,
        )
        session.add(measurement)
        session.flush()
        measurement_id = measurement.measurement_id
        session.expire(measurement)
        assert measurement.pressure_kpa == 800
        assert measurement.measured_at == instant
        assert measurement.wheel_loose is None
        assert session.get(IoTWheelMeasurement, measurement_id) is measurement
        event = PreparedMeasurement(
            tenant_id=tenant.tenant_id,
            sensor_id=sensor.sensor_id,
            external_event_id="storage-event-1",
            measured_at=instant,
            received_at=instant,
            digest="b" * 64,
            pressure_kpa=810,
            sensor_kind=sensor.sensor_kind,
        )
        decision, stored_id = store_measurement(session, event, sensor)
        assert decision == "NEW"
        assert store_measurement(session, event, sensor) == ("REPLAY", stored_id)
        conflicting = replace(event, digest="c" * 64, pressure_kpa=900)
        assert store_measurement(session, conflicting, sensor) == ("CONFLICT", stored_id)
        stored = session.get(IoTWheelMeasurement, stored_id)
        assert stored is not None
        assert stored.pressure_kpa == 810
        assert stored.digest == "b" * 64
        history = read_wheel_history(
            session,
            tenant_id=tenant.tenant_id,
            site_ids=(sensor.site_id,),
            sensor_id=sensor.sensor_id,
            start=instant - timedelta(seconds=1),
            end=instant + timedelta(seconds=1),
            limit=10,
        )
        assert {row.measurement_id for row in history} == {measurement_id, stored_id}
        empty = read_wheel_history(
            session,
            tenant_id=tenant.tenant_id,
            site_ids=(),
            sensor_id=sensor.sensor_id,
            start=instant - timedelta(seconds=1),
            end=instant + timedelta(seconds=1),
        )
        assert empty == []
        principal = Principal(uuid.uuid4(), tenant.tenant_id, "CUSTOMER", uuid.uuid4(), ())
        scope = PermissionScope("iot.registry.read", False, frozenset({sensor.site_id}), frozenset())
        auth = Authorized(principal, scope, session, FrozenClock(instant))
        points = authorized_wheel_history(
            auth,
            sensor_id=sensor.sensor_id,
            start=instant - timedelta(seconds=1),
            end=instant + timedelta(seconds=1),
        )
        assert {point.measurement_id for point in points} == {measurement_id, stored_id}
        denied_scope = replace(scope, site_ids=frozenset({tenant.sites["S2"]}))
        with pytest.raises(AppError) as denied:
            authorized_wheel_history(
                replace(auth, scope=denied_scope),
                sensor_id=sensor.sensor_id,
                start=instant - timedelta(seconds=1),
                end=instant + timedelta(seconds=1),
            )
        assert denied.value.code == "NOT_FOUND"
        foreign_principal = replace(principal, tenant_id=uuid.uuid4())
        with pytest.raises(AppError) as foreign:
            authorized_wheel_history(
                replace(auth, principal=foreign_principal),
                sensor_id=sensor.sensor_id,
                start=instant - timedelta(seconds=1),
                end=instant + timedelta(seconds=1),
            )
        assert foreign.value.code == "NOT_FOUND"
        session.rollback()


def test_registry_contracts_reject_server_fields() -> None:
    assert ManufacturerCreate(name="  Demo  ").name == "Demo"
    for name in (" ", "x" * 121, "a\x00b"):
        with pytest.raises(ValidationError):
            ManufacturerCreate(name=name)
    payload = {
        "gateway_id": str(uuid.uuid4()),
        "manufacturer_id": str(uuid.uuid4()),
        "external_id": "s1",
        "model": "Demo",
        "sensor_kind": "TPMS",
    }
    assert SensorCreate.model_validate(payload).sensor_kind == "TPMS"
    for field, value in (
        ("tenant_id", str(uuid.uuid4())),
        ("site_id", str(uuid.uuid4())),
        ("source_kind", "PHYSICAL"),
        ("status", "RETIRED"),
        ("sensor_kind", "INVALID"),
    ):
        with pytest.raises(ValidationError):
            SensorCreate.model_validate({**payload, field: value})
