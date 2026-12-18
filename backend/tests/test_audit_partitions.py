"""P8-04 tranche 1 (DB-03) : entretien des partitions mensuelles du journal d'audit.

Les créations de partitions au-delà de l'horizon de la migration 0004 sont faites dans une transaction
annulée : la base de test garde exactement les partitions de 0004.
"""

from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, create_engine, text

from app.audit.partitions import (
    PartitionMaintenanceRefused,
    check_partitions,
    ensure_partitions,
    partition_names,
)
from app.cli import main
from app.core.config import get_settings
from app.core.tenancy import PLATFORM_TENANT_ID


@pytest.fixture(scope="module")
def owner_engine() -> Iterator[Engine]:
    engine = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def app_engine() -> Iterator[Engine]:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


def month_name(offset: int) -> str:
    today = datetime.now(UTC).date()
    index = today.year * 12 + today.month - 1 + offset
    return f"audit_event_y{index // 12:04d}m{index % 12 + 1:02d}"


def properties(conn: Connection, name: str) -> dict[str, Any]:
    """Tout ce qu'une partition porte en propre, nom de la partition neutralisé."""
    rel = conn.execute(
        text(
            "SELECT c.relowner::regrole::text AS owner, c.relkind, c.relpersistence, c.relrowsecurity,"
            " c.relforcerowsecurity, coalesce(c.relacl::text, '') AS acl, c.reloptions,"
            " c.relispartition, c.relnamespace::regnamespace::text AS schema"
            " FROM pg_class c WHERE c.oid = to_regclass('public.' || :n)"
        ),
        {"n": name},
    ).one()
    indexes = conn.execute(
        text(
            "SELECT replace(split_part(pg_get_indexdef(indexrelid), ' ON ', 2), :n, 'P')"
            " FROM pg_index WHERE indrelid = to_regclass('public.' || :n) ORDER BY 1"
        ),
        {"n": name},
    ).scalars()
    triggers = conn.execute(
        text(
            "SELECT regexp_replace(tgname, '_[0-9]+$', '_N'), tgfoid::regproc::text, tgtype, tgenabled,"
            " tgparentid <> 0"
            " FROM pg_trigger WHERE tgrelid = to_regclass('public.' || :n) ORDER BY 1, 3"
        ),
        {"n": name},
    ).all()
    policies = conn.execute(
        text("SELECT count(*) FROM pg_policy WHERE polrelid = to_regclass('public.' || :n)"), {"n": name}
    ).scalar_one()
    privileges = {
        role: conn.execute(
            text("SELECT has_table_privilege(:r, 'public.' || :n, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE')"),
            {"r": role, "n": name},
        ).scalar_one()
        for role in ("mf_app", "public")
    }
    return {
        "rel": tuple(rel),
        "indexes": list(indexes),
        "triggers": [tuple(t) for t in triggers],
        "policies": policies,
        "privileges": privileges,
    }


def snapshot(conn: Connection) -> dict[str, tuple[object, ...]]:
    rows = conn.execute(
        text(
            "SELECT c.relname, c.oid, c.relfilenode, c.xmin::text, coalesce(c.relacl::text, ''),"
            " c.relrowsecurity, c.relforcerowsecurity, pg_get_expr(c.relpartbound, c.oid)"
            " FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid"
            " WHERE i.inhparent = 'public.audit_event'::regclass"
        )
    ).all()
    return {row[0]: tuple(row[1:]) for row in rows}


def test_ensure_creates_missing_partitions_like_0004(owner_engine: Engine) -> None:
    reference = month_name(0)  # créée par la migration 0004
    with owner_engine.connect() as conn:
        assert reference in partition_names(conn)
        expected = properties(conn, reference)
        assert expected["rel"][0] == "mf_owner"
        assert expected["rel"][3:5] == (True, True)  # RLS activée et forcée
        assert expected["privileges"] == {"mf_app": False, "public": False}
        assert expected["policies"] == 0  # politiques portées par la table mère
        assert expected["indexes"] and expected["triggers"]  # clonés de la table mère
        created = ensure_partitions(conn, 15)
        assert created == tuple(month_name(i) for i in (13, 14, 15))
        for name in created:
            assert properties(conn, name) == expected, name
        conn.execute(text("SET LOCAL TimeZone = 'UTC'"))
        bounds = conn.execute(
            text(
                "SELECT pg_get_expr(relpartbound, oid) FROM pg_class WHERE oid = to_regclass('public.' || :n)"
            ),
            {"n": created[0]},
        ).scalar_one()
        first = date.fromisoformat(f"{created[0][13:17]}-{created[0][18:20]}-01")
        assert f"FROM ('{first} 00:00:00+00')" in bounds
        conn.rollback()


def test_ensure_recreates_a_missing_month_inside_the_horizon(owner_engine: Engine) -> None:
    hole = month_name(6)
    with owner_engine.connect() as conn, conn.begin():
        expected = properties(conn, month_name(5))
        conn.execute(text(f"DROP TABLE public.{hole}"))  # transaction annulée ci-dessous
        report = check_partitions(conn, 12)
        assert not report.ok
        assert report.covered_months == 5
        assert report.missing == (hole,)
        assert ensure_partitions(conn, 12) == (hole,)
        assert properties(conn, hole) == expected
        assert check_partitions(conn, 12).ok
        conn.rollback()


def test_check_flags_a_month_with_unexpected_bounds_that_ensure_cannot_repair(owner_engine: Engine) -> None:
    """P11-12 : une partition au bon nom mais aux bornes fausses laisse un trou que `ensure` ne comble pas
    (elle ne touche jamais une partition existante) ; seul le contrôle le signale."""
    name = month_name(6)
    first = date.fromisoformat(f"{name[13:17]}-{name[18:20]}-01")
    with owner_engine.connect() as conn, conn.begin():
        conn.execute(text(f"DROP TABLE public.{name}"))  # transaction annulée ci-dessous
        conn.execute(
            text(
                f"CREATE TABLE public.{name} PARTITION OF public.audit_event"
                f" FOR VALUES FROM ('{first} 00:00:00+00') TO ('{first.replace(day=15)} 00:00:00+00')"
            )
        )
        report = check_partitions(conn, 12)
        assert not report.ok
        assert report.missing == (name,)
        assert report.covered_months == 5
        assert ensure_partitions(conn, 12) == ()
        assert check_partitions(conn, 12).missing == (name,)
        conn.rollback()


def test_ensure_is_idempotent_and_never_touches_existing_partitions(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn, conn.begin():
        before = snapshot(conn)
        first = ensure_partitions(conn, 14)
        middle = snapshot(conn)
        assert ensure_partitions(conn, 14) == ()
        assert snapshot(conn) == middle
        assert len(first) == 2
        # Aucune partition existante modifiée : même oid, même fichier, même ligne de catalogue (xmin),
        # mêmes droits, même RLS, mêmes bornes. Seule la contrainte implicite de la partition par défaut
        # change (PostgreSQL réécrit sa ligne de catalogue) : son xmin n'est pas comparé.
        after = snapshot(conn)
        for name, state in before.items():
            if name == "audit_event_default":
                assert after[name][:2] == state[:2] and after[name][3:] == state[3:]
            else:
                assert after[name] == state, name
        conn.rollback()


def test_cli_ensure_twice_creates_nothing_beyond_migration(
    owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with owner_engine.connect() as conn:
        before = snapshot(conn)
    for _ in range(2):
        assert main(["audit", "ensure-partitions", "--months-ahead", "12"]) == 0
        assert "aucune à créer" in capsys.readouterr().out
    with owner_engine.connect() as conn:
        assert snapshot(conn) == before


def test_ensure_refuses_application_role_and_invalid_horizon(app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        with pytest.raises(PartitionMaintenanceRefused, match="propriétaire"):
            ensure_partitions(conn, 12)
        conn.rollback()
    assert main(["audit", "ensure-partitions", "--months-ahead", "0"]) == 2
    assert main(["audit", "ensure-partitions", "--months-ahead", "37"]) == 2
    assert main(["audit", "check-partitions", "--min-months", "0"]) == 3


def test_check_reports_coverage(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["audit", "check-partitions", "--min-months", "12"]) == 0
    out = capsys.readouterr().out
    assert "OK : partition par défaut audit_event_default vide" in out
    assert "couverture future 12 mois" in out
    assert main(["audit", "check-partitions", "--min-months", "13"]) == 2
    out = capsys.readouterr().out
    assert "CRITIQUE : couverture future 12 mois" in out
    assert month_name(13) in out


def test_check_fails_when_a_row_lands_in_default_partition(
    app_engine: Engine, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["audit", "check-partitions"]) == 0
    capsys.readouterr()
    with app_engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(PLATFORM_TENANT_ID)})
        conn.execute(
            text(
                "INSERT INTO audit_event (tenant_id, actor_kind, action, entity_type, outcome, occurred_at)"
                " VALUES (:t, 'SYSTEM', 'test.partition.default', 'audit_event', 'SUCCESS',"
                " '2099-01-01T00:00:00Z')"
            ),
            {"t": PLATFORM_TENANT_ID},
        )
        try:
            assert main(["audit", "check-partitions"]) == 2
            assert "CRITIQUE : partition par défaut audit_event_default non vide" in capsys.readouterr().out
        finally:
            conn.rollback()
    # Ligne jamais validée : le VACUUM rend les pages et la partition redevient vide pour les autres tests.
    with owner_engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("VACUUM audit_event_default"))
    assert main(["audit", "check-partitions"]) == 0
