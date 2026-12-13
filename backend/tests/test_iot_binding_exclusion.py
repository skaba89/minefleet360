"""Exercise exclusion constraints with fictitious equipment in the test database."""

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_iot_registry import rejected


def test_binding_exclusion(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    app_engine = create_engine(get_settings().database_url(), hide_parameters=True)
    start = datetime(2026, 12, 8, tzinfo=UTC)
    end = start + timedelta(hours=1)
    try:
        with app_engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
            params: dict[str, object] = {"t": w.t.tenant_id, "site": w.t.sites["S1"], "vehicle": vehicle}
            manufacturer = conn.execute(
                text(
                    "INSERT INTO iot_manufacturer (tenant_id, name) "
                    "VALUES (:t, 'Test OEM') RETURNING manufacturer_id"
                ),
                params,
            ).scalar_one()
            params["m"] = manufacturer
            gateway = conn.execute(
                text(
                    "INSERT INTO iot_gateway (tenant_id, site_id, manufacturer_id, external_id, "
                    "model, source_kind) "
                    "VALUES (:t, :site, :m, 'G1', 'Test', 'SIMULATED') RETURNING gateway_id"
                ),
                params,
            ).scalar_one()
            params["g"] = gateway
            sensor_sql = text(
                "INSERT INTO iot_sensor (tenant_id, site_id, gateway_id, manufacturer_id, external_id, "
                "model, source_kind, sensor_kind) VALUES (:t, :site, :g, :m, :external, 'Test', "
                "'SIMULATED', 'TPMS') RETURNING sensor_id"
            )
            first = conn.execute(sensor_sql, {**params, "external": "S1"}).scalar_one()
            second = conn.execute(sensor_sql, {**params, "external": "S2"}).scalar_one()
        with engine.connect() as conn, conn.begin() as transaction:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
            # Transaction-local test policy: rolled back together with all binding writes.
            conn.execute(
                text(
                    "CREATE POLICY test_binding_owner ON iot_wheel_binding TO mf_owner "
                    "USING (tenant_id = current_setting('app.tenant_id')::uuid) "
                    "WITH CHECK (tenant_id = current_setting('app.tenant_id')::uuid)"
                )
            )
            insert = text(
                "INSERT INTO iot_wheel_binding (tenant_id, site_id, sensor_id, vehicle_id, "
                "position_code, valid_from, valid_to, closed_at, closed_by, close_reason) "
                "VALUES (:t, :site, :sensor, :vehicle, :pos, :start, :end, :end, :actor, 'OTHER')"
            )
            row = {**params, "actor": w.ops.user_id, "sensor": first, "pos": "FL", "start": start, "end": end}
            conn.execute(insert, row)
            with rejected(conn, "23P01"):
                conn.execute(insert, {**row, "pos": "FR"})
            with rejected(conn, "23P01"):
                conn.execute(insert, {**row, "sensor": second})
            conn.execute(insert, {**row, "sensor": second, "start": end, "end": end + timedelta(hours=1)})
            transaction.rollback()
    finally:
        app_engine.dispose()
        engine.dispose()
