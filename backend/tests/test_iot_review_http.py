"""HTTP contract for authorized physical sensor review reads."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

from app.cli import change_iot_entitlement
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot.models import IoTWheelMeasurement
from app.iot.review_storage import persist_review_events
from app.iot.wheel_review_rules import ReviewLimits
from tests.conftest import API, Api


def test_sensor_review_http_scope(client: TestClient, api: Api) -> None:
    tenant = api.tenant()
    other = api.tenant()
    assert change_iot_entitlement(tenant.tenant_id, True, "Review HTTP", True) == 0
    assert change_iot_entitlement(other.tenant_id, True, "Review HTTP isolation", True) == 0
    admin = tenant.admin.headers
    local = api.user(tenant, "OPS_MANAGER", "SITE", "S1").headers
    remote = api.user(tenant, "OPS_MANAGER", "SITE", "S2").headers
    driver = api.user(tenant, "DRIVER", "SITE", "S1").headers
    base = f"{API}/iot"
    made = client.post(f"{base}/manufacturers", headers=admin, json={"name": "Review OEM"})
    assert made.status_code == 201, made.text
    manufacturer_id = made.json()["manufacturer_id"]
    gateway = client.post(
        f"{base}/gateways",
        headers=local,
        json={
            "site_id": str(tenant.sites["S1"]),
            "manufacturer_id": manufacturer_id,
            "external_id": "RG1",
            "model": "Review",
            "source_kind": "PHYSICAL",
        },
    )
    assert gateway.status_code == 201, gateway.text
    sensor = client.post(
        f"{base}/sensors",
        headers=local,
        json={
            "gateway_id": gateway.json()["gateway_id"],
            "manufacturer_id": manufacturer_id,
            "external_id": "RS1",
            "model": "Review",
            "sensor_kind": "TPMS",
        },
    )
    assert sensor.status_code == 201, sensor.text
    assert sensor.json()["source_kind"] == "PHYSICAL"
    sensor_id = UUID(sensor.json()["sensor_id"])
    measured = datetime(2026, 12, 9, tzinfo=UTC)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        measurement = IoTWheelMeasurement(
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            sensor_id=sensor_id,
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            external_event_id="review-http",
            digest="b" * 64,
            measured_at=measured,
            received_at=measured,
            pressure_kpa=500,
        )
        db.add(measurement)
        db.flush()
        assert persist_review_events(
            db,
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            measurement_id=measurement.measurement_id,
            limits=ReviewLimits(600, 1000, 100),
            evaluated_at=measured,
            maximum_age=timedelta(minutes=5),
            future_tolerance=timedelta(seconds=5),
        ) == ("LOW_PRESSURE",)
        db.commit()
    url = f"{base}/sensors/{sensor_id}/reviews"
    period = {"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"}
    assert client.get(url, params=period).status_code == 401
    assert client.get(url, headers=driver, params=period).status_code == 403
    assert client.get(url, headers=remote, params=period).status_code == 404
    assert client.get(url, headers=other.admin.headers, params=period).status_code == 404
    assert client.get(f"{base}/sensors/{uuid4()}/reviews", headers=local, params=period).status_code == 404
    assert client.get(url, headers=local, params={**period, "limit": 501}).status_code == 422
    response = client.get(url, headers=local, params=period)
    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 1
    assert rows[0]["review_code"] == "LOW_PRESSURE"
    assert rows[0]["source_kind"] == "PHYSICAL"
    assert rows[0]["sensor_id"] == str(sensor_id)
    assert rows[0]["site_id"] == str(tenant.sites["S1"])
    assert "digest" not in rows[0]
    assert "external_event_id" not in rows[0]
