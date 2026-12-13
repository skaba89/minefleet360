"""P02-C : une requête répétée sur une connexion du pool ne bascule pas sur un plan générique."""

from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import new_session


def test_repeated_statement_keeps_custom_plans() -> None:
    with new_session() as db:
        for value in range(20):
            db.execute(text("SELECT 1 AS plan_cache_probe WHERE :value > 0"), {"value": value})
        generic, custom = db.execute(
            text(
                "SELECT sum(generic_plans), sum(custom_plans) FROM pg_prepared_statements "
                "WHERE statement LIKE '%plan_cache_probe WHERE%' AND statement NOT LIKE '%pg_prepared%'"
            )
        ).one()
        assert custom >= 10
        assert generic == 0
        # Le réglage s'ajoute au délai de verrou existant, il ne le remplace pas.
        timeout = db.scalar(text("SELECT setting::int FROM pg_settings WHERE name = 'lock_timeout'"))
        assert timeout == get_settings().db_lock_timeout_ms


def test_api_connections_do_not_compile_queries() -> None:
    with new_session() as db:
        assert db.scalar(text("SELECT current_setting('jit')")) == "off"
