"""Verify physical versus simulated provenance in real PostgreSQL."""

from datetime import UTC, datetime, timedelta

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot.models import IoTGateway, IoTManufacturer, IoTSensor, IoTWheelMeasurement
from app.iot.predictive_read import read_physical_observations
from tests.conftest import Api


def test_predictive_extraction(api: Api) -> None:
    tenant = api.tenant()
    site = tenant.sites["S1"]
    now = datetime(2026, 12, 8, tzinfo=UTC)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name="Test OEM")
        db.add(manufacturer)
        db.flush()
        for source in ("PHYSICAL", "SIMULATED"):
            gateway = IoTGateway(
                tenant_id=tenant.tenant_id,
                site_id=site,
                manufacturer_id=manufacturer.manufacturer_id,
                external_id=source,
                model="Test",
                source_kind=source,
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
                source_kind=source,
                sensor_kind="TPMS",
            )
            db.add(sensor)
            db.flush()
            db.add(
                IoTWheelMeasurement(
                    tenant_id=tenant.tenant_id,
                    site_id=site,
                    sensor_id=sensor.sensor_id,
                    source_kind=source,
                    sensor_kind="TPMS",
                    external_event_id="test-observation",
                    digest="a" * 64,
                    measured_at=now,
                    received_at=now,
                    pressure_kpa=800,
                )
            )
        db.flush()
        rows = read_physical_observations(
            db, tenant_id=tenant.tenant_id, site_id=site, start=now - timedelta(hours=1), cutoff=now
        )
        assert len(rows) == 1
        assert rows[0].source_kind == "PHYSICAL"
        assert rows[0].pressure_kpa == 800
        assert not read_physical_observations(
            db,
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S2"],
            start=now - timedelta(hours=1),
            cutoff=now,
        )
        db.rollback()
