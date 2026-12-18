"""Relevé d'observabilité P9-28/P11-23 : `monitor.snapshot()` (migration 0118) sous le rôle mf_monitor.

Exécuté sur le schéma réel (head), sous l'identité de supervision (`SET ROLE mf_monitor` depuis mf_owner,
membre SET sans héritage en dev/CI seulement, 00_bootstrap.sh) :

- la fonction voit les agrégats de TOUTES les sociétés (sans super-utilisateur ni BYPASSRLS) ;
- elle ne renvoie que des agrégats (aucune coordonnée, aucun engin, aucun identifiant de ligne) ;
- mf_monitor ne lit aucune ligne d'une table métier et n'écrit rien ;
- mf_app ne peut pas exécuter la fonction ; le contexte société de l'appelant est rétabli ;
- migration aller-retour 0118 ↔ 0117.
"""

import importlib.util
import json
import sys
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError

from alembic import command
from app.core.config import get_settings
from tests.conftest import API, Api, TenantFixture
from tests.test_iot_review_decision_migration_0106 import _alembic_config

_PATH = Path(__file__).resolve().parents[2] / "infra" / "deploy" / "observability_sql.py"
_spec = importlib.util.spec_from_file_location("observability_sql", _PATH)
assert _spec and _spec.loader
obs = importlib.util.module_from_spec(_spec)
sys.modules["observability_sql"] = obs
_spec.loader.exec_module(obs)

ALL = dict.fromkeys(obs.FEATURE_KEYS, True)
TENANT_KEYS = {"code", "demo", "status", "gps_last_received_at", "journal_last_received_at", "normalization"}
PREVIOUS = "0117"  # révision précédant 0118
POSTGIS_PUBLIC = {"public.spatial_ref_sys", "public.geography_columns", "public.geometry_columns"}
BUSINESS_READS = {
    table: f"SELECT count(*) FROM public.{table}"  # noqa: S608 - noms fixes ci-dessous
    for table in (
        "tenant",
        "fleet_gps_position",
        "ingestion_journal",
        "normalization_watermark",
        "user_account",
    )
}
_RELATIONS = (
    "SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
    " WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg_toast%'"
)


@pytest.fixture(scope="module")
def owner() -> Iterator[Engine]:
    created = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    yield created
    created.dispose()


@pytest.fixture(scope="module")
def app_engine() -> Iterator[Engine]:
    created = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    yield created
    created.dispose()


def _as_monitor(conn: Connection) -> None:
    """Même enveloppe que le collecteur (READ ONLY, UTC), sous l'identité mf_monitor."""
    conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    conn.execute(text("SET LOCAL TimeZone = 'UTC'"))
    conn.execute(text(f"SET LOCAL ROLE {obs.MONITOR_ROLE}"))
    assert conn.scalar(text("SELECT current_user")) == obs.MONITOR_ROLE


def _snapshot(owner: Engine) -> dict[str, Any]:
    with owner.connect() as conn:
        _as_monitor(conn)
        value = conn.execute(text(obs.SNAPSHOT_QUERY)).scalar_one()
        conn.rollback()
    result: dict[str, Any] = json.loads(value)
    return result


def _vehicle(client: TestClient, t: TenantFixture) -> str:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites["S1"]),
            "vehicle_category_id": category,
            "fleet_number": f"O-{uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["vehicle_id"])


def _gps(app_engine: Engine, client: TestClient, t: TenantFixture, received: datetime) -> None:
    vehicle = _vehicle(client, t)
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
        conn.execute(
            text(
                "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude,"
                " longitude, accuracy_m, recorded_at, received_at)"
                " VALUES (:t, :v, :s, 'traceur-fictif', 9.5, -13.7, 10, :at, :at)"
            ),
            {"t": str(t.tenant_id), "v": vehicle, "s": str(t.sites["S1"]), "at": received},
        )


def test_role_de_supervision_sans_privilege_eleve(owner: Engine) -> None:
    with owner.connect() as conn:
        role = conn.execute(
            text(
                "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication, rolinherit"
                " FROM pg_roles WHERE rolname = :r"
            ),
            {"r": obs.MONITOR_ROLE},
        ).one()
        executable = conn.execute(
            text(
                "SELECT has_function_privilege(:r, 'monitor.snapshot()', 'EXECUTE'),"
                " has_function_privilege('mf_app', 'monitor.snapshot()', 'EXECUTE'),"
                " has_function_privilege('public', 'monitor.snapshot()', 'EXECUTE')"
            ),
            {"r": obs.MONITOR_ROLE},
        ).one()
        definer = conn.execute(
            text(
                "SELECT p.prosecdef, p.proconfig FROM pg_proc p"
                " WHERE p.oid = 'monitor.snapshot()'::regprocedure"
            )
        ).one()
    assert tuple(role) == (False, False, False, False, False, False)
    assert tuple(executable) == (True, False, False)
    assert definer.prosecdef is True
    assert "search_path=pg_catalog, pg_temp" in definer.proconfig


def test_releve_de_toutes_les_societes_sous_mf_monitor(
    owner: Engine, app_engine: Engine, api: Api, client: TestClient
) -> None:
    a, b = api.tenant(), api.tenant()
    received_a = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=7)
    received_b = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=42)
    _gps(app_engine, client, a, received_a)
    _gps(app_engine, client, b, received_b)

    snapshot = _snapshot(owner)

    assert snapshot["schema"] == obs.SCHEMA_VERSION
    assert obs.parse_features(snapshot["features"]) == ALL
    assert snapshot["database"]["in_recovery"] is False
    by_code = {t["code"]: t for t in snapshot["tenants"]}
    # Les deux sociétés sont visibles (pas seulement une), jamais la société technique de la plateforme.
    assert {a.code, b.code} <= set(by_code)
    with app_engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', app.platform_tenant_id()::text, true)"))
        platform = conn.scalar(text("SELECT code FROM tenant WHERE tenant_id = app.platform_tenant_id()"))
        conn.rollback()
    assert platform and platform not in by_code
    assert len(by_code) == len(snapshot["tenants"])
    assert by_code[a.code]["gps_last_received_at"] == received_a.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert by_code[b.code]["gps_last_received_at"] == received_b.strftime("%Y-%m-%dT%H:%M:%SZ")
    for code in (a.code, b.code):
        tenant = by_code[code]
        assert set(tenant) == TENANT_KEYS
        assert tenant["journal_last_received_at"] is None
        assert tenant["normalization"] == []
    audit = snapshot["audit_partitions"]
    assert isinstance(audit["covered_months"], int) and audit["covered_months"] >= -1
    assert audit["scan_months"] == obs.AUDIT_SCAN_MONTHS
    assert audit["default_bytes"] == 0
    # Agrégats seulement : aucune coordonnée, aucun traceur, aucun identifiant de ligne ni de société.
    dumped = json.dumps(snapshot)
    for forbidden in ("-13.7", "9.5", "traceur-fictif", str(a.tenant_id), str(b.tenant_id)):
        assert forbidden not in dumped


def test_contexte_de_l_appelant_retabli(owner: Engine) -> None:
    with owner.connect() as conn:
        _as_monitor(conn)
        conn.execute(text("SELECT set_config('app.tenant_id', 'valeur-appelant', true)"))
        conn.execute(text(obs.SNAPSHOT_QUERY)).scalar_one()
        assert conn.scalar(text("SELECT current_setting('app.tenant_id', true)")) == "valeur-appelant"
        conn.rollback()


def test_liste_des_societes_reservee_au_releve(owner: Engine, api: Api) -> None:
    """Le contexte plateforme seul ne donne au propriétaire aucune société de plus (iot-entitlement, 0082)."""
    api.tenant()
    with owner.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', app.platform_tenant_id()::text, true)"))
        before = conn.scalar(text("SELECT count(*) FROM tenant"))
        assert before == 0
        conn.execute(text(f"SET LOCAL ROLE {obs.MONITOR_ROLE}"))
        conn.execute(text(obs.SNAPSHOT_QUERY)).scalar_one()
        conn.execute(text("RESET ROLE"))
        # Marqueur retiré en sortie : toujours aucune société visible hors du relevé.
        assert conn.scalar(text("SELECT current_setting('app.monitor_snapshot', true)")) == ""
        assert conn.scalar(text("SELECT count(*) FROM tenant")) == 0
        conn.rollback()


def test_couverture_identique_a_check_partitions(owner: Engine) -> None:
    from app.audit.partitions import check_partitions

    with owner.connect() as conn:
        report = check_partitions(conn, 1)
        conn.rollback()
    snapshot = _snapshot(owner)
    assert snapshot["audit_partitions"]["covered_months"] == min(report.covered_months, obs.AUDIT_SCAN_MONTHS)


def test_mf_monitor_ne_lit_aucune_ligne_metier(owner: Engine, api: Api) -> None:
    api.tenant()
    with owner.connect() as conn:
        readable = conn.execute(
            text(
                _RELATIONS + " AND c.relkind IN ('r', 'p', 'v', 'm', 'f')"
                " AND (has_table_privilege(:r, c.oid, 'SELECT')"
                "      OR has_any_column_privilege(:r, c.oid, 'SELECT'))"
            ),
            {"r": obs.MONITOR_ROLE},
        ).scalars()
        # Catalogues PostGIS seulement (lisibles par PUBLIC, sans donnée société).
        assert set(readable) <= POSTGIS_PUBLIC
        for statement in BUSINESS_READS.values():
            _refused(conn, statement)
        conn.rollback()


def _refused(conn: Connection, statement: str) -> None:
    """Exécute `statement` sous mf_monitor dans un point de reprise annulé : refus de droit attendu."""
    savepoint = conn.begin_nested()
    conn.execute(text(f"SET LOCAL ROLE {obs.MONITOR_ROLE}"))
    with pytest.raises(DBAPIError, match="permission denied"):
        conn.execute(text(statement))
    savepoint.rollback()


def test_mf_monitor_n_ecrit_rien(owner: Engine) -> None:
    with owner.connect() as conn:
        writable = conn.execute(
            text(
                _RELATIONS + " AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')"
                " AND (has_table_privilege(:r, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE')"
                "      OR has_any_column_privilege(:r, c.oid, 'INSERT,UPDATE'))"
            ),
            {"r": obs.MONITOR_ROLE},
        ).scalars()
        assert list(writable) == []
        schemas = conn.execute(
            text(
                "SELECT nspname FROM pg_namespace WHERE has_schema_privilege(:r, oid, 'CREATE')"
                " AND nspname NOT LIKE 'pg_temp%' AND nspname NOT LIKE 'pg_toast_temp%'"
            ),
            {"r": obs.MONITOR_ROLE},
        ).scalars()
        assert list(schemas) == []
        # Hors transaction en lecture seule aussi : écriture refusée par les droits, pas par READ ONLY.
        for statement in (
            "INSERT INTO public.tenant (code) VALUES ('x')",
            "UPDATE public.tenant SET status = status",
            "DELETE FROM public.audit_event",
            "CREATE TABLE monitor.x (i int)",
            "CREATE TABLE public.x (i int)",
        ):
            _refused(conn, statement)
        conn.rollback()


def test_mf_app_ne_peut_pas_executer_le_releve(app_engine: Engine, api: Api) -> None:
    t = api.tenant()
    with app_engine.connect() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
        with pytest.raises(DBAPIError, match="permission denied"):
            conn.execute(text(obs.SNAPSHOT_QUERY))
        conn.rollback()


def test_releve_en_lecture_seule(owner: Engine) -> None:
    script = obs.read_only_script(obs.SNAPSHOT_QUERY)
    assert "READ ONLY" in script and script.rstrip().endswith("ROLLBACK;")
    with owner.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        with pytest.raises(DBAPIError):
            conn.execute(text("CREATE TEMP TABLE obs_probe (x int)"))
        conn.rollback()
    # La fonction elle-même s'exécute dans une transaction READ ONLY (aucune écriture interne).
    assert _snapshot(owner)["schema"] == obs.SCHEMA_VERSION


def test_detection_rejette_une_reponse_inattendue() -> None:
    with pytest.raises(ValueError):
        obs.parse_features({"ingestion_journal": True})
    with pytest.raises(ValueError):
        obs.parse_features({**ALL, "ingestion_journal": "yes"})


def test_migration_aller_retour(owner: Engine) -> None:
    command.downgrade(_alembic_config(), PREVIOUS)
    try:
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT to_regnamespace('monitor')")) is None
            assert (
                conn.scalar(text("SELECT count(*) FROM pg_policies WHERE policyname LIKE 'monitor_owner_%'"))
                == 0
            )
    finally:
        command.upgrade(_alembic_config(), "head")
    with owner.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM pg_policies WHERE policyname LIKE 'monitor_owner_%'")) == 4
        )
        assert conn.scalar(
            text("SELECT has_function_privilege(:r, 'monitor.snapshot()', 'EXECUTE')"),
            {"r": obs.MONITOR_ROLE},
        )
    assert _snapshot(owner)["schema"] == obs.SCHEMA_VERSION
