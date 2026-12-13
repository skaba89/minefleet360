"""P09-B — capteurs simulés de la galerie : SIMULATED, historique lisible, revue vide."""

import contextlib
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.billing.models import TenantSubscription
from app.cli import main
from app.core.clock import SystemClock
from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_login_tenant_code, set_tenant_context
from app.iot.entitlement import provisioning_enabled
from app.iot.history_access import authorized_wheel_history
from app.iot.models import IoTGateway, IoTSensor, IoTWheelMeasurement
from app.iot.review_access import authorized_sensor_reviews
from app.seed import SeedRefused, _Actor, _user_id, seed
from app.seed_gallery import POINTS, SENSORS, TENANT_CODE, seed_gallery


def test_simulated_sensors_feed_history_without_physical_claim(client: TestClient) -> None:
    with contextlib.suppress(SeedRefused):  # déjà chargé par tests/test_seed.py dans la même session
        seed()
    with new_session() as db:
        set_login_tenant_code(db, TENANT_CODE)
        tenant_id = db.execute(
            text("SELECT tenant_id FROM tenant WHERE code = :c"), {"c": TENANT_CODE}
        ).scalar_one()

    assert main(["seed-fictif-galerie"]) == 0
    assert main(["seed-fictif-galerie"]) == 3  # réexécution refusée

    ops = _Actor(
        tenant_id, _user_id(tenant_id, f"ops_manager@{TENANT_CODE}.example.com"), "CUSTOMER", SystemClock()
    )
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        # L'activation ouverte pour le chargement est refermée ; les deux changements sont audités.
        assert provisioning_enabled(db, tenant_id) is False
        assert (
            db.scalar(text("SELECT count(*) FROM audit_event WHERE action = 'iot.entitlement.change'")) == 2
        )
        for model in (IoTGateway, IoTSensor, IoTWheelMeasurement):
            assert db.scalars(select(model.source_kind).distinct()).all() == ["SIMULATED"]
        assert db.scalar(text("SELECT count(*) FROM iot_wheel_review_event")) == 0
        assert db.scalar(select(TenantSubscription.status)) == "TRIAL"
        sensors = db.execute(text("SELECT sensor_id, external_id FROM iot_sensor")).all()
    assert {s.external_id for s in sensors} == {external_id for external_id, _ in SENSORS}

    now = datetime.now(UTC)
    for sensor in sensors:
        auth = ops.auth("iot.registry.read")
        try:
            period = {"sensor_id": sensor.sensor_id, "start": now - timedelta(hours=24), "end": now}
            assert len(authorized_wheel_history(auth, limit=500, **period)) == POINTS
            assert authorized_sensor_reviews(auth, limit=100, **period) == []
        finally:
            auth.db.close()


@pytest.mark.parametrize("env", ["staging", "production"])
def test_simulated_sensors_refused_outside_test(monkeypatch: pytest.MonkeyPatch, env: str) -> None:
    monkeypatch.setattr(get_settings(), "env", env)
    with pytest.raises(SeedRefused):
        seed_gallery()
    assert main(["seed-fictif-galerie"]) == 3
