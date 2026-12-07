"""Verify the read-only wheel binding table with the actual application role."""

from sqlalchemy import create_engine, text

from app.core.config import get_settings


def test_binding_table_remains_read_only() -> None:
    engine = create_engine(get_settings().database_url(), hide_parameters=True)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT has_table_privilege('iot_wheel_binding', 'SELECT')"))
            for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
                assert not conn.scalar(
                    text("SELECT has_table_privilege('iot_wheel_binding', :privilege)"),
                    {"privilege": privilege},
                )
            flags = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid = 'iot_wheel_binding'::regclass"
                )
            ).one()
            assert tuple(flags) == (True, True)
    finally:
        engine.dispose()
