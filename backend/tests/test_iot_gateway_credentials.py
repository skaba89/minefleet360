"""Exercise gateway credential constraints with the restricted application role."""

from sqlalchemy import create_engine, text

from app.core.config import get_settings
from tests.conftest import Api
from tests.test_iot_registry import rejected


def test_gateway_credential_storage_isolation(api: Api) -> None:
    first = api.tenant()
    second = api.tenant()
    engine = create_engine(get_settings().database_url(), hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(first.tenant_id)})
            manufacturer_id = conn.execute(
                text(
                    "INSERT INTO iot_manufacturer (tenant_id, name) VALUES (:t, 'Credential OEM') "
                    "RETURNING manufacturer_id"
                ),
                {"t": first.tenant_id},
            ).scalar_one()
            gateway = text(
                "INSERT INTO iot_gateway (tenant_id, site_id, manufacturer_id, "
                "external_id, model, source_kind) "
                "VALUES (:t, :site, :m, :external, 'Test', :source) RETURNING gateway_id"
            )
            scope = {"t": first.tenant_id, "site": first.sites["S1"], "m": manufacturer_id}
            physical = conn.execute(
                gateway, {**scope, "external": "physical-1", "source": "PHYSICAL"}
            ).scalar_one()
            simulated = conn.execute(
                gateway, {**scope, "external": "simulated-1", "source": "SIMULATED"}
            ).scalar_one()
            insert = text(
                "INSERT INTO iot_gateway_credential (tenant_id, gateway_id, site_id, source_kind, "
                "verifier, expires_at) VALUES (:t, :g, :site, :source, :v, now() + interval '1 day') "
                "RETURNING credential_id"
            )
            params = {**scope, "g": physical, "source": "PHYSICAL", "v": "a" * 64}
            credential_id = conn.execute(insert, params).scalar_one()
            with rejected(conn, "23505"):
                conn.execute(insert, params)
            with rejected(conn, "23514"):
                conn.execute(insert, {**params, "v": "invalid"})
            with rejected(conn, "23503"):
                conn.execute(insert, {**params, "g": simulated, "v": "b" * 64})
            with rejected(conn, "23503"):
                conn.execute(insert, {**params, "site": first.sites["S2"], "v": "c" * 64})
            with rejected(conn, "42501"):
                conn.execute(text("UPDATE iot_gateway_credential SET revoked_at = now()"))
            with rejected(conn, "42501"):
                conn.execute(text("DELETE FROM iot_gateway_credential"))
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(second.tenant_id)})
            count = conn.execute(
                text("SELECT count(*) FROM iot_gateway_credential WHERE credential_id = :id"),
                {"id": credential_id},
            ).scalar_one()
            assert count == 0
    finally:
        engine.dispose()
