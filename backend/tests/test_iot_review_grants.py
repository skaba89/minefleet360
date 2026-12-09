"""Verify review ledger is append-only for the application role."""

from sqlalchemy import create_engine, text

from app.core.config import get_settings


def test_review_ledger_is_append_only() -> None:
    engine = create_engine(get_settings().database_url(), hide_parameters=True)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT has_table_privilege('iot_wheel_review_event', 'SELECT')"))
            assert conn.scalar(text("SELECT has_table_privilege('iot_wheel_review_event', 'INSERT')"))
            for privilege in ("UPDATE", "DELETE", "TRUNCATE"):
                assert not conn.scalar(
                    text("SELECT has_table_privilege('iot_wheel_review_event', :privilege)"),
                    {"privilege": privilege},
                )
            flags = conn.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
                    "WHERE oid = 'iot_wheel_review_event'::regclass"
                )
            ).one()
            assert tuple(flags) == (True, True)
    finally:
        engine.dispose()
