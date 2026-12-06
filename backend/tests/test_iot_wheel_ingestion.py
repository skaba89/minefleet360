"""Exercise authenticated wheel ingestion in a real tenant transaction."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.core.db import new_session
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
from tests.conftest import Api


def test_authenticated_ingestion(api: Api) -> None:
    tenant = api.tenant()
    now = datetime.now(UTC)
    secret, verifier = issue_machine_credential()
    with new_session() as db:
        db.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.tenant_id)})
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name="Ingestion OEM")
        db.add(manufacturer)
        db.flush()
        gateway = IoTGateway(
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="ingest-gateway",
            model="Test",
            source_kind="PHYSICAL",
        )
        db.add(gateway)
        db.flush()
        sensor = IoTSensor(
            tenant_id=tenant.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=gateway.site_id,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="ingest-sensor",
            model="Test",
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
        )
        credential = IoTGatewayCredential(
            tenant_id=tenant.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=gateway.site_id,
            source_kind="PHYSICAL",
            verifier=verifier,
            created_at=now,
            expires_at=now + timedelta(hours=1),
        )
        db.add_all([sensor, credential])
        db.flush()
        measurement = WheelMeasurement(
            external_event_id="evt-1", measured_at=now, sensor_kind="TPMS", pressure_kpa=800
        )
        args = {
            "tenant_id": tenant.tenant_id,
            "credential_id": credential.credential_id,
            "secret": secret,
            "sensor_id": sensor.sensor_id,
            "measurement": measurement,
            "received_at": now,
            "future_tolerance": timedelta(seconds=30),
            "maximum_age": timedelta(hours=1),
        }
        result = ingest_wheel_event(db, **args)
        assert result is not None
        decision, stored_id = result
        assert decision == "NEW"
        assert ingest_wheel_event(db, **args) == ("REPLAY", stored_id)
        changed = measurement.model_copy(update={"pressure_kpa": 900})
        assert ingest_wheel_event(db, **{**args, "measurement": changed}) == ("CONFLICT", stored_id)
        wrong_secret, _ = issue_machine_credential()
        assert ingest_wheel_event(db, **{**args, "secret": wrong_secret}) is None
        other_gateway = IoTGateway(
            tenant_id=tenant.tenant_id,
            site_id=gateway.site_id,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="other-gateway",
            model="Test",
            source_kind="PHYSICAL",
        )
        db.add(other_gateway)
        db.flush()
        other_sensor = IoTSensor(
            tenant_id=tenant.tenant_id,
            gateway_id=other_gateway.gateway_id,
            site_id=other_gateway.site_id,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="other-sensor",
            model="Test",
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
        )
        db.add(other_sensor)
        db.flush()
        assert ingest_wheel_event(db, **{**args, "sensor_id": other_sensor.sensor_id}) is None
        stored = db.scalar(select(IoTWheelMeasurement))
        assert stored is not None
        assert stored.measurement_id == stored_id
        assert stored.pressure_kpa == 800
        db.rollback()
