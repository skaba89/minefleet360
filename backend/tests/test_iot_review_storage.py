"""Exercise review storage, replay and read projection on real PostgreSQL."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, Principal
from app.core.clock import FrozenClock
from app.core.db import new_session
from app.core.errors import AppError
from app.core.tenancy import set_tenant_context
from app.iot.models import IoTGateway, IoTManufacturer, IoTSensor, IoTWheelMeasurement
from app.iot.review_access import authorized_review_history, authorized_sensor_reviews
from app.iot.review_storage import persist_review_events
from app.iot.wheel_review_rules import ReviewLimits
from tests.conftest import Api


def test_review_storage_roundtrip(api: Api) -> None:
    tenant = api.tenant()
    other = api.tenant()
    site = tenant.sites["S1"]
    now = datetime(2026, 12, 9, tzinfo=UTC)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        manufacturer = IoTManufacturer(tenant_id=tenant.tenant_id, name="Review test OEM")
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
        db.add(sensor)
        db.flush()
        measurement = IoTWheelMeasurement(
            tenant_id=tenant.tenant_id,
            site_id=site,
            sensor_id=sensor.sensor_id,
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            external_event_id="review-test",
            digest="a" * 64,
            measured_at=now,
            received_at=now,
            pressure_kpa=500,
        )
        db.add(measurement)
        db.flush()
        mid = measurement.measurement_id

        def persist() -> tuple[str, ...]:
            return persist_review_events(
                db,
                tenant_id=tenant.tenant_id,
                site_id=site,
                measurement_id=mid,
                limits=ReviewLimits(600, 1000, 100),
                evaluated_at=now,
                maximum_age=timedelta(minutes=5),
                future_tolerance=timedelta(seconds=5),
            )

        assert persist() == ("LOW_PRESSURE",)
        assert persist() == ()
        principal = Principal(uuid4(), tenant.tenant_id, "CUSTOMER", uuid4(), ())
        scope = PermissionScope("iot.registry.read", False, frozenset({site}), frozenset())
        auth = Authorized(principal, scope, db, FrozenClock(now))
        rows = authorized_review_history(auth, site_id=site, start=now, end=now + timedelta(seconds=1))
        with pytest.raises(AppError):
            authorized_review_history(
                auth, site_id=other.sites["S1"], start=now, end=now + timedelta(seconds=1)
            )
        wide_scope = PermissionScope("iot.registry.read", True, frozenset(), frozenset())
        wide_auth = Authorized(principal, wide_scope, db, FrozenClock(now))
        with pytest.raises(AppError):
            authorized_review_history(
                wide_auth, site_id=other.sites["S1"], start=now, end=now + timedelta(seconds=1)
            )
        assert (
            authorized_sensor_reviews(
                auth, sensor_id=sensor.sensor_id, start=now, end=now + timedelta(seconds=1)
            )
            == rows
        )
        denied = Authorized(
            principal,
            PermissionScope("iot.registry.manage", False, frozenset({site}), frozenset()),
            db,
            FrozenClock(now),
        )
        with pytest.raises(AppError) as denied_review:
            authorized_sensor_reviews(
                denied, sensor_id=sensor.sensor_id, start=now, end=now + timedelta(seconds=1)
            )
        assert denied_review.value.code == "PERMISSION_DENIED"
        outside_site = Authorized(
            principal,
            PermissionScope("iot.registry.read", False, frozenset({tenant.sites["S2"]}), frozenset()),
            db,
            FrozenClock(now),
        )
        with pytest.raises(AppError) as hidden_site:
            authorized_sensor_reviews(
                outside_site, sensor_id=sensor.sensor_id, start=now, end=now + timedelta(seconds=1)
            )
        assert hidden_site.value.code == "NOT_FOUND"
        other_auth = Authorized(
            Principal(uuid4(), other.tenant_id, "CUSTOMER", uuid4(), ()),
            PermissionScope("iot.registry.read", True, frozenset(), frozenset()),
            db,
            FrozenClock(now),
        )
        with pytest.raises(AppError) as foreign_tenant:
            authorized_sensor_reviews(
                other_auth, sensor_id=sensor.sensor_id, start=now, end=now + timedelta(seconds=1)
            )
        assert foreign_tenant.value.code == "NOT_FOUND"
        with pytest.raises(AppError) as unknown_sensor:
            authorized_sensor_reviews(auth, sensor_id=uuid4(), start=now, end=now + timedelta(seconds=1))
        assert unknown_sensor.value.code == "NOT_FOUND"
        assert len(rows) == 1
        assert rows[0].measurement_id == mid
        assert rows[0].source_kind == "PHYSICAL"
        assert rows[0].review_code == "LOW_PRESSURE"
        set_tenant_context(db, other.tenant_id)
        assert db.scalar(text("SELECT count(*) FROM iot_wheel_review_event")) == 0
        with pytest.raises(ValueError, match="measurement not found"):
            persist()
        db.rollback()
