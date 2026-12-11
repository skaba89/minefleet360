"""Synthetic device fixtures on real PostgreSQL, not hardware acceptance."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot.ingestion_review import ingest_and_review
from app.iot.machine_credentials import issue_machine_credential
from app.iot.measurements import WheelMeasurement
from app.iot.models import IoTGateway, IoTGatewayCredential, IoTManufacturer, IoTSensor, IoTWheelMeasurement
from app.iot.persisted_deviation import persisted_sensor_deviation
from app.iot.pressure_deviation import PressureDeviation
from app.iot.tpms_adapter import adapt_tpms
from app.iot.tpms_request import TpmsRequest
from app.iot.wheel_review_rules import ReviewLimits
from tests.conftest import Api


def test_authenticated_ingestion_review_replay_and_revocation(api: Api) -> None:
    tenant = api.tenant()
    site = tenant.sites["S1"]
    now = datetime(2026, 12, 10, tzinfo=UTC)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name="Ingestion test OEM")
        db.add(manufacturer)
        db.flush()
        gateway = IoTGateway(
            tenant_id=tenant.tenant_id,
            site_id=site,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="G1",
            model="Test",
            source_kind="PHYSICAL",
        )
        db.add(gateway)
        db.flush()
        sensor = IoTSensor(
            tenant_id=tenant.tenant_id,
            site_id=site,
            gateway_id=gateway.gateway_id,
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="S1",
            model="Test",
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
        )
        secret, verifier = issue_machine_credential()
        credential = IoTGatewayCredential(
            tenant_id=tenant.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=site,
            source_kind="PHYSICAL",
            verifier=verifier,
            created_at=now - timedelta(hours=1),
            expires_at=now + timedelta(hours=1),
        )
        db.add_all([sensor, credential])
        db.flush()
        event = TpmsRequest(
            external_event_id="event-1", measured_at=now, pressure=5, unit="bar"
        ).to_measurement()

        def submit(token: str, measurement: WheelMeasurement):
            return ingest_and_review(
                db,
                tenant_id=tenant.tenant_id,
                credential_id=credential.credential_id,
                secret=token,
                sensor_id=sensor.sensor_id,
                measurement=measurement,
                received_at=now,
                future_tolerance=timedelta(seconds=5),
                maximum_age=timedelta(minutes=5),
                limits=ReviewLimits(600, 1000, 100),
            )

        assert submit("invalid", event) is None
        first = submit(secret, event)
        assert first is not None
        assert first[0] == "NEW"
        assert first[2] == ("LOW_PRESSURE",)
        equivalent = adapt_tpms(external_event_id="event-1", measured_at=now, pressure=500, unit="kPa")
        assert submit(secret, equivalent) == ("REPLAY", first[1], ())
        changed = event.model_copy(update={"pressure_kpa": 800})
        assert submit(secret, changed) == ("CONFLICT", first[1], ())
        db.execute(
            text("INSERT INTO iot_credential_revocation (tenant_id, credential_id) VALUES (:t, :c)"),
            {"t": tenant.tenant_id, "c": credential.credential_id},
        )
        assert submit(secret, event) is None
        assert db.scalar(text("SELECT count(*) FROM iot_wheel_measurement")) == 1
        assert db.scalar(text("SELECT count(*) FROM iot_wheel_review_event")) == 1
        for index, pressure in enumerate((780, 800, 820), start=1):
            instant = now - timedelta(minutes=index)
            db.add(
                IoTWheelMeasurement(
                    tenant_id=tenant.tenant_id,
                    site_id=site,
                    sensor_id=sensor.sensor_id,
                    source_kind="PHYSICAL",
                    sensor_kind="TPMS",
                    external_event_id=f"historical-{index}",
                    digest="a" * 64,
                    measured_at=instant,
                    received_at=instant,
                    pressure_kpa=pressure,
                )
            )
        db.flush()
        result = persisted_sensor_deviation(
            db,
            tenant_id=tenant.tenant_id,
            site_id=site,
            measurement_id=first[1],
            start=now - timedelta(hours=1),
            minimum_samples=3,
        )
        assert result == PressureDeviation(-300, 15)
        assert (
            persisted_sensor_deviation(
                db,
                tenant_id=tenant.tenant_id,
                site_id=tenant.sites["S2"],
                measurement_id=first[1],
                start=now - timedelta(hours=1),
                minimum_samples=3,
            )
            is None
        )
        db.rollback()
