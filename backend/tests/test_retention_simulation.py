"""FINAL99 P7-10 : simulation de conservation — strictement en lecture seule, par société, sous RLS.

Données FICTIVES créées par chaque test (codes uniques). Aucune purge ni anonymisation n'est exécutée :
les tests le prouvent par empreinte md5 des tables avant/après, capture des instructions SQL émises,
transaction READ ONLY vérifiée et absence d'identifiant de transaction d'écriture.
"""

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError

from app.cli import main, run_retention_simulation
from app.core.config import get_settings
from app.core.db import get_engine, new_session
from app.core.tenancy import PLATFORM_TENANT_ID, set_tenant_context
from app.governance.retention import (
    CATEGORIES,
    RULES,
    Policy,
    PolicyError,
    parse_as_of,
    parse_policy,
    simulate,
    summary,
)
from tests.conftest import API, Api, TenantFixture

AS_OF = datetime.now(UTC).replace(microsecond=0)
ALL_30 = {"version": 1, "categories": {c: {"retention_days": 30} for c in CATEGORIES}}
CATALOG = Path(__file__).resolve().parents[2] / "docs" / "data_catalog.yaml"


def _vehicle(client: TestClient, t: TenantFixture, site: str) -> uuid.UUID:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites[site]),
            "vehicle_category_id": category,
            "fleet_number": f"R-{uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    return uuid.UUID(resp.json()["vehicle_id"])


def _write(tenant_id: uuid.UUID, sql: str, rows: list[dict[str, Any]]) -> None:
    """Insertion de données de TEST (mf_app, contexte RLS de la société) — jamais par le code simulé."""
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
            conn.execute(text(sql), rows)
    finally:
        engine.dispose()


def _positions(t: TenantFixture, vehicle: uuid.UUID, site: str, times: list[datetime]) -> None:
    _write(
        t.tenant_id,
        "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, longitude, "
        "accuracy_m, recorded_at, received_at) VALUES (:tenant, :vehicle, :site, 'traceur-fictif', 9.5, "
        "-13.7, 10, :at, :at)",
        [{"tenant": t.tenant_id, "vehicle": vehicle, "site": t.sites[site], "at": at} for at in times],
    )


def _alert(
    t: TenantFixture, vehicle: uuid.UUID, site: str, opened: datetime, closed: datetime | None
) -> None:
    _write(
        t.tenant_id,
        "INSERT INTO gps_alert (tenant_id, site_id, vehicle_id, kind, opened_at, last_measured_at, "
        "closed_at, latitude, longitude) VALUES (:tenant, :site, :vehicle, 'SIGNAL_LOST', :opened, "
        ":opened, :closed, 9.5, -13.7)",
        [
            {
                "tenant": t.tenant_id,
                "site": t.sites[site],
                "vehicle": vehicle,
                "opened": opened,
                "closed": closed,
            }
        ],
    )


def _quarantine(t: TenantFixture, vehicle: uuid.UUID, received: datetime, discarded: bool) -> None:
    _write(
        t.tenant_id,
        "INSERT INTO fleet_gps_quarantined_position (tenant_id, vehicle_id, site_id, device_id, latitude, "
        "longitude, recorded_at, received_at, status, discarded_by, discarded_at, discard_reason) VALUES "
        "(:tenant, :vehicle, :site, 'traceur-fictif', 9.5, -13.7, :recorded, :received, :status, :by, "
        ":at, :reason)",
        [
            {
                "tenant": t.tenant_id,
                "vehicle": vehicle,
                "site": t.sites["S1"],
                "recorded": received + timedelta(days=1, seconds=1 if discarded else 0),
                "received": received,
                "status": "DISCARDED" if discarded else "PENDING",
                "by": t.admin.user_id if discarded else None,
                "at": received if discarded else None,
                "reason": "Rejet fictif de test" if discarded else None,
            }
        ],
    )


@dataclass
class World:
    t: TenantFixture
    other: TenantFixture


@pytest.fixture(scope="module")
def w(api: Api, client: TestClient) -> World:
    t, other = api.tenant(), api.tenant()
    a, b = _vehicle(client, t, "S1"), _vehicle(client, t, "S2")
    _positions(t, a, "S1", [AS_OF - timedelta(days=40, minutes=i) for i in range(3)])
    _positions(t, a, "S1", [AS_OF - timedelta(days=1)])
    _positions(t, b, "S2", [AS_OF - timedelta(days=35, minutes=i) for i in range(2)])
    _alert(t, b, "S2", AS_OF - timedelta(days=33), None)  # alerte ouverte : protège les positions de B
    _alert(t, a, "S1", AS_OF - timedelta(days=60), AS_OF - timedelta(days=59))
    _quarantine(t, a, AS_OF - timedelta(days=45), discarded=False)
    _quarantine(t, a, AS_OF - timedelta(days=44), discarded=True)
    o = _vehicle(client, other, "S1")
    _positions(other, o, "S1", [AS_OF - timedelta(days=50, minutes=i) for i in range(4)])
    return World(t=t, other=other)


def _category(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(c for c in report["categories"] if c["category"] == name)


def _table(report: dict[str, Any], name: str) -> dict[str, Any]:
    return next(t for c in report["categories"] for t in c["tables"] if t["table"] == name)


def _fingerprints(tenant_ids: list[uuid.UUID]) -> dict[str, str]:
    """Empreinte md5 du contenu complet de chaque table examinée (et des référentiels), par société."""
    tables = sorted({r.table for r in RULES} | {"tenant", "site", "vehicle", "user_role_assignment"})
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    prints: dict[str, str] = {}
    try:
        for tenant_id in tenant_ids:
            with engine.begin() as conn:
                conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant_id)})
                for table in tables:
                    prints[f"{tenant_id}:{table}"] = conn.execute(
                        text(
                            f"SELECT count(*)::text || ':' || md5(COALESCE(string_agg(x::text, '|' "  # noqa: S608
                            f"ORDER BY x::text), '')) FROM {table} x"
                        )
                    ).scalar_one()
    finally:
        engine.dispose()
    return prints


@pytest.fixture
def statements() -> Iterator[list[str]]:
    captured: list[str] = []

    def capture(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        captured.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", capture)
    try:
        yield captured
    finally:
        event.remove(engine, "before_cursor_execute", capture)


def test_simulation_is_strictly_read_only(w: World, statements: list[str]) -> None:
    before = _fingerprints([w.t.tenant_id, w.other.tenant_id])
    report = run_retention_simulation(w.t.tenant_id, ALL_30, AS_OF)
    after = _fingerprints([w.t.tenant_id, w.other.tenant_id])
    assert before == after
    assert report["read_only_transaction"] is True
    assert report["write_transaction_id_assigned"] is False
    assert report["mode"] == "SIMULATION" and report["approved_policy"] is False
    assert statements, "aucune instruction capturée"
    allowed = ("SELECT", "WITH", "SHOW", "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    offenders = [s for s in statements if not s.lstrip().upper().startswith(allowed)]
    assert offenders == []
    assert statements[0].startswith("SET TRANSACTION")
    # Chaque anonymisation reste une prévisualisation : rien n'est exécuté.
    for category in report["categories"]:
        for table in category["tables"]:
            preview = (table["candidates"] or {}).get("anonymization_preview")
            assert preview is None or preview["executed"] is False


def test_read_only_transaction_really_refuses_writes(w: World) -> None:
    db = new_session()
    try:
        db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        set_tenant_context(db, w.t.tenant_id)
        with pytest.raises(DBAPIError, match="read-only transaction"):
            db.execute(text("UPDATE gps_alert SET acknowledgement_note = 'x' WHERE false"))
    finally:
        db.rollback()
        db.close()


def test_simulate_refuses_write_capable_or_foreign_context(w: World) -> None:
    db = new_session()
    try:
        set_tenant_context(db, w.t.tenant_id)
        with pytest.raises(RuntimeError, match="lecture seule"):
            simulate(db, w.t.tenant_id, Policy(), AS_OF)
    finally:
        db.rollback()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        set_tenant_context(db, w.other.tenant_id)
        with pytest.raises(RuntimeError, match="contexte tenant"):
            simulate(db, w.t.tenant_id, Policy(), AS_OF)
    finally:
        db.rollback()
        db.close()


def test_counts_protections_sites_and_volume(w: World) -> None:
    report = run_retention_simulation(w.t.tenant_id, ALL_30, AS_OF)
    gps = _table(report, "fleet_gps_position")["candidates"]
    assert gps["rows"] == 5 and gps["protected_rows"] == 2 and gps["eligible_rows"] == 3
    assert gps["protected_by_reason"] == {"exception:open_gps_alert": 2, "exception:open_hse_incident": 0}
    assert gps["oldest"] == (AS_OF - timedelta(days=40, minutes=2)).isoformat()
    assert gps["newest"] == (AS_OF - timedelta(days=35)).isoformat()
    assert gps["estimated_bytes"] > gps["eligible_estimated_bytes"] > 0
    assert [(s["site_code"], s["rows"], s["protected_rows"]) for s in gps["by_site"]] == [
        ("S1", 3, 0),
        ("S2", 2, 2),
    ]
    assert _category(report, "gps_raw")["cutoff"] == (AS_OF - timedelta(days=30)).isoformat()

    quarantine = _table(report, "fleet_gps_quarantined_position")["candidates"]
    assert (quarantine["rows"], quarantine["protected_rows"]) == (2, 1)
    assert quarantine["protected_by_reason"] == {"exception:quarantine_pending_review": 1}

    alerts = _table(report, "gps_alert")
    assert (alerts["candidates"]["rows"], alerts["candidates"]["protected_rows"]) == (2, 1)
    preview = {
        f["column"]: f["would_replace_values"]
        for f in alerts["candidates"]["anonymization_preview"]["fields"]
    }
    assert preview == {"latitude": 1, "longitude": 1, "acknowledgement_note": 0}
    assert alerts["technical_blockers"]["not_null_fields_to_replace"] == ["latitude", "longitude"]
    assert alerts["technical_blockers"]["referenced_by"] == ["notification_outbox"]

    audit = _table(report, "audit_event")
    assert audit["candidates"]["eligible_rows"] == 0  # le journal d'audit n'est jamais éligible
    assert audit["candidates"]["protected_rows"] == audit["candidates"]["rows"]
    assert audit["technical_blockers"]["append_only_triggers"]
    gps_blockers = _table(report, "fleet_gps_position")["technical_blockers"]
    assert gps_blockers["append_only_triggers"] == ["tg_fleet_gps_position_append_only"]
    assert gps_blockers["app_role_can_delete"] is False and gps_blockers["rls_forced"] is True
    # P9-06 : la ligne normalisée part avec la position (cascade), elle ne bloque pas la purge.
    assert gps_blockers["referenced_by"] == []
    assert gps_blockers["deleted_in_cascade"] == ["gps_position_normalized"]


def test_tenant_isolation(w: World) -> None:
    mine = run_retention_simulation(w.t.tenant_id, ALL_30, AS_OF)
    theirs = run_retention_simulation(w.other.tenant_id, ALL_30, AS_OF)
    assert _table(theirs, "fleet_gps_position")["candidates"]["rows"] == 4
    assert _table(theirs, "fleet_gps_position")["inventory"]["total_rows"] == 4
    assert _table(mine, "fleet_gps_position")["inventory"]["total_rows"] == 6
    assert _table(theirs, "gps_alert")["candidates"]["rows"] == 0
    other_sites = {s["site_id"] for s in _table(theirs, "fleet_gps_position")["candidates"]["by_site"]}
    assert other_sites == {str(w.other.sites["S1"])}
    assert str(w.t.tenant_id) not in json.dumps(theirs)
    with pytest.raises(LookupError):
        run_retention_simulation(uuid.uuid4(), ALL_30, AS_OF)
    with pytest.raises(LookupError):
        run_retention_simulation(PLATFORM_TENANT_ID, ALL_30, AS_OF)


def test_missing_policy_is_not_configured_never_nothing_to_purge(w: World) -> None:
    report = run_retention_simulation(
        w.t.tenant_id, {"version": 1, "categories": {"gps_raw": {"retention_days": None}}}, AS_OF
    )
    for category in report["categories"]:
        assert category["status"] == "NOT_CONFIGURED"
        assert category["cutoff"] is None
        assert all(t["candidates"] is None for t in category["tables"])
    # L'inventaire reste fourni : la donnée existe, seule la durée manque.
    assert _table(report, "fleet_gps_position")["inventory"]["total_rows"] == 6
    text_summary = summary(report)
    assert text_summary.count("NON CONFIGURÉE") == len(CATEGORIES)
    assert "0 concernées" not in text_summary and "éligibles" not in text_summary
    assert report["legal_hold"]["status"] == "NOT_MODELED"


@pytest.mark.parametrize(
    ("policy", "message"),
    [
        ({"version": 1, "categories": {"gps_raw": {"retention_days": -1}}}, "au moins 1 jour"),
        ({"version": 1, "categories": {"gps_raw": {"retention_days": 0}}}, "au moins 1 jour"),
        ({"version": 1, "categories": {"gps_raw": {"retention_days": 36501}}}, "au plus"),
        ({"version": 1, "categories": {"gps_raw": {"retention_days": 1.5}}}, "entier"),
        ({"version": 1, "categories": {"gps_raw": {"retention_days": True}}}, "entier"),
        ({"version": 1, "categories": {"gps_raw": {"retention_days": "180"}}}, "entier"),
        ({"version": 1, "categories": {"positions": {"retention_days": 30}}}, "catégorie inconnue"),
        ({"version": 1, "categories": {"gps_raw": {"days": 30}}}, "retention_days"),
        ({"version": 1, "categories": [], "x": 1}, "clés inconnues"),
        ({"categories": {}}, "version"),
        ({"version": 1, "categories": []}, "objet"),
        ([], "objet JSON"),
    ],
)
def test_invalid_policy_is_refused(policy: object, message: str) -> None:
    with pytest.raises(PolicyError, match=message):
        parse_policy(policy)


def test_as_of_requires_timezone_and_is_normalized_to_utc() -> None:
    with pytest.raises(PolicyError, match="fuseau"):
        parse_as_of("2026-06-01T12:00:00")
    with pytest.raises(PolicyError, match="invalide"):
        parse_as_of("hier")
    assert parse_as_of("2026-06-01T14:00:00+02:00") == datetime(2026, 6, 1, 12, tzinfo=UTC)


def test_empty_tenant_reports_zero_not_unconfigured(api: Api) -> None:
    empty = api.tenant()
    report = run_retention_simulation(empty.tenant_id, ALL_30, AS_OF)
    for name in (
        "fleet_gps_position",
        "fleet_gps_quarantined_position",
        "gps_alert",
        "iot_wheel_measurement",
    ):
        table = _table(report, name)
        assert table["inventory"] == {"total_rows": 0, "in_scope_rows": 0, "oldest": None, "newest": None}
        assert table["candidates"]["rows"] == 0 and table["candidates"]["oldest"] is None
        assert table["candidates"]["by_site"] == []
    assert all(c["status"] == "CONFIGURED" for c in report["categories"])


def test_date_bounds_are_strict_and_timezone_independent(api: Api, client: TestClient) -> None:
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    as_of = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    cutoff = as_of - timedelta(days=10)
    micro = timedelta(microseconds=1)
    _positions(t, vehicle, "S1", [cutoff - micro, cutoff, cutoff + micro])
    # Document échu le 2026-05-22 : instant retenu = 2026-05-23T00:00:00Z (fin de journée UTC).
    _write(
        t.tenant_id,
        "INSERT INTO vehicle_document (tenant_id, vehicle_id, doc_type, reference, valid_until) "
        "VALUES (:tenant, :vehicle, 'INSURANCE', 'POLICE-FICTIVE', DATE '2026-05-22')",
        [{"tenant": t.tenant_id, "vehicle": vehicle}],
    )
    policy = {
        "version": 1,
        "categories": {"gps_raw": {"retention_days": 10}, "documents": {"retention_days": 10}},
    }
    report = run_retention_simulation(t.tenant_id, policy, as_of)
    gps = _table(report, "fleet_gps_position")["candidates"]
    assert gps["rows"] == 1 and gps["oldest"] == gps["newest"] == (cutoff - micro).isoformat()
    # 23/05 00:00Z est postérieur à la date limite (22/05 12:00Z) : exclu.
    assert _table(report, "vehicle_document")["candidates"]["rows"] == 0
    later = run_retention_simulation(t.tenant_id, policy, as_of + timedelta(hours=12, microseconds=1))
    assert _table(later, "vehicle_document")["candidates"]["rows"] == 1
    assert _table(later, "vehicle_document")["candidates"]["oldest"] == "2026-05-23T00:00:00+00:00"
    # Même instant exprimé dans un autre fuseau, session PostgreSQL en Asia/Tokyo : résultat identique.
    db = new_session()
    try:
        db.execute(text("SET TRANSACTION READ ONLY"))
        db.execute(text("SET LOCAL TimeZone = 'Asia/Tokyo'"))
        set_tenant_context(db, t.tenant_id)
        tokyo = simulate(db, t.tenant_id, parse_policy(policy), parse_as_of("2026-06-01T21:00:00+09:00"))
    finally:
        db.rollback()
        db.close()
    assert tokyo["categories"] == report["categories"]
    assert tokyo["as_of"] == "2026-06-01T12:00:00+00:00"


def test_anonymization_preview_never_exposes_personal_values(api: Api, client: TestClient) -> None:
    t = api.tenant()
    leaving = api.user(t, "HR")
    version = client.get(f"{API}/users/{leaving.user_id}", headers=t.admin.headers).headers["ETag"]
    resp = client.post(
        f"{API}/users/{leaving.user_id}/deactivate", headers={**t.admin.headers, "If-Match": version}
    )
    assert resp.status_code == 200, resp.text
    policy = {"version": 1, "categories": {"accounts_drivers": {"retention_days": 1}}}
    report = run_retention_simulation(t.tenant_id, policy, datetime.now(UTC) + timedelta(days=3))
    accounts = _table(report, "user_account")
    assert accounts["candidates"]["rows"] == 1
    preview = {f["column"]: f for f in accounts["candidates"]["anonymization_preview"]["fields"]}
    assert set(preview) >= {"email", "display_name", "phone"}
    eligible = accounts["candidates"]["eligible_rows"]
    assert preview["email"]["would_replace_values"] == eligible
    assert accounts["inventory"]["in_scope_rows"] == 1
    dumped = json.dumps(report, ensure_ascii=False)
    assert leaving.email not in dumped and "Nom-Test" not in dumped
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        anonymized = db.execute(
            text("SELECT anonymized_at FROM user_account WHERE user_account_id = :u"), {"u": leaving.user_id}
        ).scalar_one()
    assert anonymized is None  # rien n'a été anonymisé


def test_cli_outputs_stable_json_and_refuses_bad_input(w: World, tmp_path: Path, capsys: Any) -> None:
    policy_file = tmp_path / "politique.json"
    policy_file.write_text(json.dumps(ALL_30), encoding="utf-8")
    base = ["retention-simulate", "--tenant-id", str(w.t.tenant_id), "--policy", str(policy_file)]
    as_of = ["--as-of", AS_OF.isoformat()]
    out1, out2 = tmp_path / "a.json", tmp_path / "b.json"
    assert main([*base, *as_of, "--format", "json", "--json-out", str(out1)]) == 0
    assert main([*base, *as_of, "--format", "json", "--json-out", str(out2)]) == 0
    assert out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")
    assert json.loads(out1.read_text(encoding="utf-8"))["format"] == "minefleet.retention-simulation/1"
    capsys.readouterr()
    assert main([*base, *as_of]) == 0
    assert "SIMULATION de conservation" in capsys.readouterr().out
    assert main([*base, *as_of, "--json-out", str(out1)]) == 2  # jamais d'écrasement
    bad = tmp_path / "mauvaise.json"
    bad.write_text(
        json.dumps({"version": 1, "categories": {"gps_raw": {"retention_days": -5}}}), encoding="utf-8"
    )
    assert main(["retention-simulate", "--tenant-id", str(w.t.tenant_id), "--policy", str(bad)]) == 2
    bad.write_text("{pas du json", encoding="utf-8")
    assert main(["retention-simulate", "--tenant-id", str(w.t.tenant_id), "--policy", str(bad)]) == 2
    assert main([*base, "--as-of", "2026-06-01T12:00:00"]) == 2
    assert main(["retention-simulate", "--tenant-id", str(uuid.uuid4()), "--policy", str(policy_file)]) == 3


def test_rules_match_database_catalog_and_data_catalog(w: World) -> None:
    """Le registre ne doit pas sous-estimer les protections : toute clé étrangère entrante d'une table
    à supprimer est couverte par un garde, et chaque champ remplacé est classé dans le catalogue Data."""
    report = run_retention_simulation(w.t.tenant_id, {"version": 1}, AS_OF)
    catalog = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))["tables"]
    for rule in RULES:
        blockers = _table(report, rule.table)["technical_blockers"]
        if rule.action == "DELETE" and rule.whole_table_reason is None:
            assert set(blockers["referenced_by"]) == {name for name, _ in rule.fk_guards}, rule.table
        assert blockers["rls_forced"] is True, rule.table
        entry = catalog[rule.table]
        classified = {
            c for key in ("personal", "free_text", "location", "secret") for c in entry.get(key, [])
        }
        missing = {f.column for f in rule.anonymized_fields} - classified
        assert missing == set(), (rule.table, missing)
    assert {r.category for r in RULES} == set(CATEGORIES)


def _owner_scalar(sql: str) -> Any:
    engine = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            return conn.execute(text(sql)).scalar_one()
    finally:
        engine.dispose()


@pytest.mark.xfail(
    strict=True,
    reason="Défaut constaté sur cedd11c (P7-10) : app.purge_gps_positions supprime sans trace d'audit, "
    "toutes sociétés confondues. Correctif = migration (fichier tenu par le flux Data Quality ce cycle).",
)
def test_defect_gps_purge_function_writes_an_audit_trace() -> None:
    definition = _owner_scalar(
        "SELECT pg_get_functiondef('app.purge_gps_positions(timestamptz, boolean)'::regprocedure)"
    )
    assert "audit_event" in definition


@pytest.mark.xfail(
    strict=True,
    reason="Défaut constaté sur cedd11c (P7-10) : aucune purge possible de fleet_gps_quarantined_position "
    "(ni fonction propriétaire, ni DELETE applicatif). Correctif = migration après décision juridique.",
)
def test_defect_gps_quarantine_has_a_purge_path() -> None:
    functions = _owner_scalar(
        "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname = 'app' AND p.prosrc ILIKE '%DELETE FROM%fleet_gps_quarantined_position%'"
    )
    assert functions >= 1
