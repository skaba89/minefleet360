"""Droits réels du rôle applicatif : ouvrir et clore une association, jamais la réécrire ni la supprimer."""

from sqlalchemy import create_engine, text

from app.core.config import get_settings


def test_application_can_only_open_and_close_bindings() -> None:
    engine = create_engine(get_settings().database_url(), hide_parameters=True)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT has_table_privilege('iot_wheel_binding', 'SELECT')"))
            for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                assert not conn.scalar(
                    text("SELECT has_table_privilege('iot_wheel_binding', :privilege)"),
                    {"privilege": privilege},
                )
            columns = {
                privilege: set(
                    conn.scalars(
                        text(
                            "SELECT attname FROM pg_attribute WHERE attrelid = 'iot_wheel_binding'::regclass "
                            "AND attnum > 0 AND NOT attisdropped "
                            "AND has_column_privilege('iot_wheel_binding', attname, :privilege)"
                        ),
                        {"privilege": privilege},
                    )
                )
                for privilege in ("INSERT", "UPDATE")
            }
            # Sans `valid_to` à l'insertion, aucune association ne naît close, donc hors contrôle de site.
            assert columns["INSERT"] == {
                "tenant_id",
                "site_id",
                "sensor_id",
                "vehicle_id",
                "tyre_id",
                "position_code",
                "valid_from",
                "created_by",
            }
            assert columns["UPDATE"] == {"valid_to", "closed_at", "closed_by", "close_reason"}
            flags = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid = 'iot_wheel_binding'::regclass"
                )
            ).one()
            assert tuple(flags) == (True, True)
    finally:
        engine.dispose()
