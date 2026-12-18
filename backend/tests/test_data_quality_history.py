"""Historique et export de la qualité des données (FINAL99 P7, lots 08-09).

Exécutions figées en ajout seul, jamais « conforme » sans donnée, rejeu idempotent, course PostgreSQL,
isolation société et site, masquage par droit de module, échec partiel, données tardives, volumétrie,
export CSV neutralisé et journalisé, aller-retour de migration.
"""

import csv
import dataclasses
import io
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.data_quality import export, history, service
from app.fleet.gps_models import FleetGpsPosition
from tests.conftest import API, Api, TenantFixture
from tests.test_data_quality import NOT_READ_BY_ADMIN, _vehicle
from tests.test_iot_registry import rejected
from tests.test_iot_review_decision_migration_0106 import _alembic_config

RUNS = f"{API}/data-quality/runs"
HISTORY = f"{API}/data-quality/history"
CODES = [check.code for check in service.CHECKS]


def _post(client: TestClient, headers: dict[str, str], key: str | None = None, **body: object) -> Any:
    return client.post(RUNS, headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex}, json=body)


def _run(client: TestClient, headers: dict[str, str], **body: object) -> dict[str, Any]:
    resp = _post(client, headers, **body)
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _by_code(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {result["code"]: result for result in run["results"]}


def _history(client: TestClient, headers: dict[str, str], **params: object) -> dict[str, Any]:
    resp = client.get(HISTORY, headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _insert_runs(
    t: TenantFixture, runs: list[tuple[datetime, uuid.UUID | None, dict[str, tuple[str, Any, Any]]]]
) -> None:
    """Exécutions synthétiques datées : (fin de période, site, {contrôle: (état, examinés, anomalies)})."""
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        run_rows, result_rows = [], []
        for end, site, results in runs:
            run_id = uuid.uuid4()
            run_rows.append(
                {
                    "run": run_id,
                    "tenant": t.tenant_id,
                    "site": site,
                    "start": end - timedelta(days=30),
                    "end": end,
                    "actor": t.admin.user_id,
                }
            )
            for check in service.CHECKS:
                if check.code in results:
                    state, examined, anomalies = results[check.code]
                    result_rows.append(
                        {
                            "tenant": t.tenant_id,
                            "run": run_id,
                            "code": check.code,
                            "domain": check.domain,
                            "bound": check.period_bound,
                            "source": check.data_source,
                            "state": state,
                            "examined": examined,
                            "anomalies": anomalies,
                        }
                    )
        db.execute(
            text(
                "INSERT INTO data_quality_run (data_quality_run_id, tenant_id, site_id, period_days, "
                "period_start, period_end, trigger_source, outcome, requested_by, started_at, finished_at) "
                "VALUES (:run, :tenant, :site, 30, :start, :end, 'API', 'COMPLETE', :actor, :end, :end)"
            ),
            run_rows,
        )
        db.execute(
            text(
                "INSERT INTO data_quality_result (tenant_id, data_quality_run_id, check_code, check_version, "
                "domain, period_bound, data_source, state, examined, anomalies) VALUES (:tenant, :run, "
                ":code, 1, :domain, :bound, :source, :state, :examined, :anomalies)"
            ),
            result_rows,
        )
        db.commit()


# --- Exécution ----------------------------------------------------------------------------------------


def test_empty_company_is_never_recorded_as_conforme(client: TestClient, api: Api) -> None:
    t = api.tenant()
    run = _run(client, t.admin.headers)
    results = _by_code(run)
    assert list(results) == CODES
    assert run["site_id"] is None and run["trigger_source"] == "API" and run["outcome"] == "COMPLETE"
    # L'administrateur ne lit pas les pesées : NON_AUTORISE, jamais mesuré ni conforme.
    weighing = results["WEIGHING_ENTERED_MANUALLY"]
    assert (weighing["state"], weighing["examined"], weighing["anomalies"]) == ("NON_AUTORISE", None, None)
    for code in NOT_READ_BY_ADMIN:
        assert (results[code]["state"], results[code]["examined"]) == ("NON_AUTORISE", None)
    others = [r for code, r in results.items() if code not in NOT_READ_BY_ADMIN]
    assert {(r["state"], r["examined"], r["anomalies"]) for r in others} == {("DONNEES_INSUFFISANTES", 0, 0)}
    assert all(r["version"] == 1 and r["data_source"] for r in others)
    assert "score" not in str(run).lower()
    events = client.get(
        f"{API}/audit-events", headers=t.admin.headers, params={"action": "data_quality.run"}
    ).json()["items"]
    assert [e["entity_id"] for e in events] == [run["run_id"]]


def test_states_follow_counts_and_past_runs_are_never_rewritten(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1", rated_payload_kg=30_000)
    first = _run(client, t.admin.headers, period_days=7)
    assert _by_code(first)["VEHICLE_WITHOUT_RATED_PAYLOAD"]["state"] == "CONFORME"
    assert (first["period_days"], _by_code(first)["VEHICLE_WITHOUT_RATED_PAYLOAD"]["examined"]) == (7, 1)
    _vehicle(client, t, "S1")
    second = _by_code(_run(client, t.admin.headers))["VEHICLE_WITHOUT_RATED_PAYLOAD"]
    assert (second["state"], second["examined"], second["anomalies"]) == ("NON_CONFORME", 2, 1)
    rows = _history(client, t.admin.headers, check_code="VEHICLE_WITHOUT_RATED_PAYLOAD")["items"]
    assert [(r["state"], r["examined"]) for r in rows] == [("NON_CONFORME", 2), ("CONFORME", 1)]
    assert rows[1]["run_id"] == first["run_id"]


def test_database_refuses_rewrites_and_incoherent_states(client: TestClient, api: Api) -> None:
    t = api.tenant()
    run = _run(client, t.admin.headers)
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    try:
        with engine.connect() as conn:
            for table in ("data_quality_run", "data_quality_result"):
                conn.execute(text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
            key = {"id": run["run_id"]}
            for statement in (
                "UPDATE data_quality_run SET outcome = 'FAILED' WHERE data_quality_run_id = :id",
                "DELETE FROM data_quality_run WHERE data_quality_run_id = :id",
                "UPDATE data_quality_result SET state = 'CONFORME' WHERE data_quality_run_id = :id",
                "DELETE FROM data_quality_result WHERE data_quality_run_id = :id",
            ):
                with rejected(conn, "MF001"):
                    conn.execute(text(statement), key)
            conn.rollback()
    finally:
        engine.dispose()
    # Rien à examiner ne peut pas être enregistré conforme, même hors de l'API.
    for state, examined, anomalies in (("CONFORME", 0, 0), ("NON_CONFORME", 3, 0), ("NON_EVALUE", 0, 0)):
        with pytest.raises(Exception, match="ck_data_quality_result_counts"):
            _insert_runs(t, [(datetime.now(UTC), None, {"GPS_CLOCK_SUSPECT": (state, examined, anomalies)})])


def test_idempotent_replay_and_key_reuse(client: TestClient, api: Api) -> None:
    t = api.tenant()
    key = uuid.uuid4().hex
    first = _post(client, t.admin.headers, key, period_days=30)
    replay = _post(client, t.admin.headers, key, period_days=30)
    assert first.status_code == replay.status_code == 201, replay.text
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert replay.json() == first.json()
    reused = _post(client, t.admin.headers, key, period_days=7)
    assert reused.status_code == 422 and reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    missing = client.post(RUNS, headers=t.admin.headers, json={})
    assert missing.status_code == 422
    assert (
        client.post(
            RUNS, headers={**t.admin.headers, "Idempotency-Key": "-mauvaise cle"}, json={}
        ).status_code
        == 422
    )
    assert _history(client, t.admin.headers)["total"] == len(CODES)


def test_concurrent_runs_race_on_postgresql(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1")
    barrier = Barrier(4)
    same = uuid.uuid4().hex

    def post(key: str) -> tuple[int, str | None]:
        barrier.wait(timeout=10)
        resp = _post(client, t.admin.headers, key)
        return resp.status_code, resp.json().get("run_id")

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(post, [same, same, uuid.uuid4().hex, uuid.uuid4().hex]))
    assert {code for code, _ in outcomes} <= {201, 409}
    same_runs = {run for (code, run) in outcomes[:2] if code == 201}
    assert len(same_runs) == 1
    rows = _history(client, t.admin.headers, page_size=200)["items"]
    assert len({r["run_id"] for r in rows}) == 3
    assert all(r["state"] != "CONFORME" or r["examined"] > 0 for r in rows)


# --- Isolation et droits ------------------------------------------------------------------------------


def test_site_and_company_isolation(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    site_ops = api.user(a, "OPS_MANAGER", "SITE", "S1")
    tenant_run = _run(client, a.admin.headers)
    s1 = _run(client, site_ops.headers, site_id=str(a.sites["S1"]))
    s2 = _run(client, a.admin.headers, site_id=str(a.sites["S2"]))
    assert s1["site_id"] == str(a.sites["S1"])
    # Un compte de site ne mesure pas la société entière.
    refused = _post(client, site_ops.headers)
    assert refused.status_code == 422 and refused.json()["details"][0]["field"] == "site_id"
    bodies = []
    for site in (a.sites["S2"], b.sites["S1"], uuid.uuid4()):
        for resp in (
            _post(client, site_ops.headers, site_id=str(site)),
            client.get(HISTORY, headers=site_ops.headers, params={"site_id": str(site)}),
            client.get(f"{HISTORY}/compare", headers=site_ops.headers, params={"site_id": str(site)}),
            client.get(f"{HISTORY}/trend", headers=site_ops.headers, params={"site_id": str(site)}),
            client.get(f"{HISTORY}/export", headers=site_ops.headers, params={"site_id": str(site)}),
        ):
            assert resp.status_code == 404, resp.text
            bodies.append({k: v for k, v in resp.json().items() if k != "request_id"})
    assert all(body == bodies[0] for body in bodies)
    # Lecture du compte de site : son site seulement, ni la société entière ni S2.
    assert {r["run_id"] for r in _history(client, site_ops.headers)["items"]} == {s1["run_id"]}
    assert {r["run_id"] for r in _history(client, a.admin.headers)["items"]} == {
        tenant_run["run_id"],
        s1["run_id"],
        s2["run_id"],
    }
    filtered = _history(client, a.admin.headers, site_id=str(a.sites["S2"]))["items"]
    assert {r["run_id"] for r in filtered} == {s2["run_id"]}
    # Société B : rien de A, et un site de A est inconnu.
    assert _history(client, b.admin.headers)["total"] == 0
    foreign = client.get(HISTORY, headers=b.admin.headers, params={"site_id": str(a.sites["S1"])})
    assert foreign.status_code == 404
    export_b = client.get(f"{HISTORY}/export", headers=b.admin.headers)
    assert export_b.status_code == 200 and tenant_run["run_id"] not in export_b.text
    trend_b = client.get(f"{HISTORY}/trend", headers=b.admin.headers).json()
    assert all(item["points"] == [] for item in trend_b["items"])
    # Une clé rejouée par une autre société crée sa propre exécution, jamais celle de A.
    key = uuid.uuid4().hex
    mine = _post(client, a.admin.headers, key).json()["run_id"]
    theirs = _post(client, b.admin.headers, key).json()["run_id"]
    assert mine != theirs


def test_reader_without_module_right_sees_masked_counts(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    run = _run(client, ops.headers)
    weighing = _by_code(run)["WEIGHING_ENTERED_MANUALLY"]
    assert weighing["state"] == "DONNEES_INSUFFISANTES" and weighing["masked"] is False
    # L'administrateur ne lit pas les pesées : il voit l'exécution, pas ses compteurs de pesée.
    row = _history(client, t.admin.headers, check_code="WEIGHING_ENTERED_MANUALLY")["items"][0]
    assert (row["state"], row["examined"], row["anomalies"], row["masked"]) == (
        "NON_AUTORISE",
        None,
        None,
        True,
    )
    compare = client.get(f"{HISTORY}/compare", headers=t.admin.headers).json()
    masked = next(i for i in compare["items"] if i["code"] == "WEIGHING_ENTERED_MANUALLY")
    assert masked["masked"] and masked["b"] == {"runs": 0, "states": {}, "last": None}
    exported = client.get(f"{HISTORY}/export", headers=t.admin.headers).text
    assert "Masqué : votre rôle ne lit pas le module" in exported


def test_roles_without_permission_are_refused(client: TestClient, api: Api) -> None:
    t = api.tenant()
    mechanic = api.user(t, "MECHANIC")
    for method, url in (("POST", RUNS), ("GET", HISTORY), ("GET", f"{HISTORY}/export")):
        resp = client.request(method, url, headers={**mechanic.headers, "Idempotency-Key": "k1"}, json={})
        assert resp.status_code == 403
    auditor = api.user(t, "AUDITOR")
    assert _post(client, auditor.headers).status_code == 403
    assert client.get(f"{HISTORY}/export", headers=auditor.headers).status_code == 200


# --- Échec partiel, données tardives ------------------------------------------------------------------


def test_partial_failure_is_recorded_without_hiding_other_checks(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    _vehicle(client, t, "S1")
    broken = {
        "VEHICLE_WITHOUT_METER_READING": "SELECT colonne_absente AS entity_id FROM vehicle",
        "GPS_CLOCK_SUSPECT": (
            "SELECT NULL::uuid AS entity_id, NULL::text AS reference, NULL::uuid AS site_id, "
            "false AS failing FROM pg_sleep(2)"
        ),
    }
    patched = tuple(
        dataclasses.replace(c, source=broken[c.code]) if c.code in broken else c for c in service.CHECKS
    )
    monkeypatch.setattr(service, "CHECKS", patched)
    monkeypatch.setattr(history, "CHECK_TIMEOUT_MS", 200)
    run = _run(client, ops.headers)
    results = _by_code(run)
    assert run["outcome"] == "PARTIAL"
    assert (
        results["VEHICLE_WITHOUT_METER_READING"]["state"],
        results["VEHICLE_WITHOUT_METER_READING"]["error_code"],
    ) == ("INDISPONIBLE", "QUERY_FAILED")
    assert (results["GPS_CLOCK_SUSPECT"]["state"], results["GPS_CLOCK_SUSPECT"]["error_code"]) == (
        "INDISPONIBLE",
        "TIMEOUT",
    )
    assert results["GPS_CLOCK_SUSPECT"]["examined"] is None
    assert results["VEHICLE_WITHOUT_RATED_PAYLOAD"]["state"] == "NON_CONFORME"
    # Le message de la base n'est jamais renvoyé.
    assert "colonne_absente" not in str(run)
    monkeypatch.setattr(history, "RUN_BUDGET_SECONDS", -1.0)
    exhausted = _run(client, ops.headers)
    assert exhausted["outcome"] == "FAILED"
    assert {r["state"] for r in exhausted["results"]} == {"NON_EVALUE"}


def test_late_data_appears_in_new_runs_only(client: TestClient, api: Api) -> None:
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    before = _run(client, t.admin.headers)
    assert _by_code(before)["GPS_CLOCK_SUSPECT"]["state"] == "DONNEES_INSUFFISANTES"
    now = datetime.now(UTC)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        # Position arrivée en retard, datée dans la période de la première exécution.
        db.add(
            FleetGpsPosition(
                tenant_id=t.tenant_id,
                vehicle_id=uuid.UUID(vehicle),
                site_id=t.sites["S1"],
                device_id="B-TARD",
                latitude=10.0,
                longitude=-12.0,
                recorded_at=now - timedelta(days=3),
                received_at=now - timedelta(days=2),
                clock_skew_suspect=True,
            )
        )
        db.commit()
    after = _run(client, t.admin.headers)
    gps = _by_code(after)["GPS_CLOCK_SUSPECT"]
    assert (gps["state"], gps["examined"], gps["anomalies"]) == ("NON_CONFORME", 1, 1)
    rows = _history(client, t.admin.headers, check_code="GPS_CLOCK_SUSPECT")["items"]
    assert [(r["run_id"], r["state"]) for r in rows] == [
        (after["run_id"], "NON_CONFORME"),
        (before["run_id"], "DONNEES_INSUFFISANTES"),
    ]


# --- Comparaison et tendance --------------------------------------------------------------------------


def test_compare_two_periods_and_simple_trend(client: TestClient, api: Api) -> None:
    t = api.tenant()
    now = datetime.now(UTC)
    code = "VEHICLE_WITHOUT_RATED_PAYLOAD"
    _insert_runs(
        t,
        [
            (now - timedelta(days=50), None, {code: ("NON_CONFORME", 10, 4)}),
            (now - timedelta(days=40), None, {code: ("NON_CONFORME", 10, 3)}),
            (now - timedelta(days=20), None, {code: ("DONNEES_INSUFFISANTES", 0, 0)}),
            (now - timedelta(days=10), None, {code: ("NON_CONFORME", 10, 2)}),
            (now - timedelta(days=5), None, {code: ("CONFORME", 10, 0)}),
            # Autre périmètre : n'entre ni dans la comparaison ni dans la tendance de la société.
            (now - timedelta(days=4), t.sites["S1"], {code: ("NON_CONFORME", 10, 9)}),
        ],
    )
    compare = client.get(f"{HISTORY}/compare", headers=t.admin.headers).json()
    item = next(i for i in compare["items"] if i["code"] == code)
    assert item["a"]["runs"] == 2 and item["a"]["last"]["anomalies"] == 3
    assert item["b"]["runs"] == 3
    assert item["b"]["states"] == {"DONNEES_INSUFFISANTES": 1, "NON_CONFORME": 1, "CONFORME": 1}
    assert item["b"]["last"]["state"] == "CONFORME" and item["anomalies_change"] == -3
    empty = next(i for i in compare["items"] if i["code"] == "GPS_CLOCK_SUSPECT")
    assert empty["anomalies_change"] is None and empty["a"]["last"] is None
    trend = client.get(f"{HISTORY}/trend", headers=t.admin.headers, params={"check_code": code}).json()
    assert [i["code"] for i in trend["items"]] == [code]
    assert [p["anomalies"] for p in trend["items"][0]["points"]] == [4, 3, 0, 2, 0]
    assert (trend["items"][0]["measured_points"], trend["items"][0]["direction"]) == (4, "BAISSE")
    site = client.get(
        f"{HISTORY}/trend",
        headers=t.admin.headers,
        params={"check_code": code, "site_id": str(t.sites["S1"])},
    ).json()["items"][0]
    assert (len(site["points"]), site["direction"]) == (1, "INDETERMINE")
    custom = client.get(
        f"{HISTORY}/compare",
        headers=t.admin.headers,
        params={
            "a_start": (now - timedelta(days=55)).isoformat(),
            "a_end": (now - timedelta(days=45)).isoformat(),
            "b_start": (now - timedelta(days=45)).isoformat(),
            "b_end": (now - timedelta(days=35)).isoformat(),
        },
    ).json()
    assert next(i for i in custom["items"] if i["code"] == code)["anomalies_change"] == -1
    for params in (
        {"a_start": now.isoformat(), "a_end": (now - timedelta(days=1)).isoformat()},
        {"start": (now - timedelta(days=400)).isoformat()},
    ):
        path = "compare" if "a_start" in params else "trend"
        assert client.get(f"{HISTORY}/{path}", headers=t.admin.headers, params=params).status_code == 422


def test_direction_ignores_unmeasured_points() -> None:
    def point(state: str, anomalies: int | None) -> Any:
        return history.TrendPoint(
            run_id=uuid.uuid4(),
            executed_at=datetime.now(UTC),
            state=state,  # type: ignore[arg-type]
            examined=None if anomalies is None else 5,
            anomalies=anomalies,
        )

    assert history.direction([point("CONFORME", 0), point("DONNEES_INSUFFISANTES", 0)]) == (1, "INDETERMINE")
    assert history.direction(
        [point("CONFORME", 0), point("INDISPONIBLE", None), point("NON_CONFORME", 2)]
    ) == (2, "HAUSSE")
    assert history.direction([point("NON_CONFORME", 2), point("NON_CONFORME", 2)]) == (2, "STABLE")


# --- Volumétrie et export -----------------------------------------------------------------------------


def test_volume_pagination_and_bounded_export(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    now = datetime.now(UTC)
    every = {c.code: ("NON_CONFORME", 50, 1) for c in service.CHECKS}
    _insert_runs(t, [(now - timedelta(minutes=i), None, every) for i in range(400)])
    started = time.monotonic()
    page = _history(client, t.admin.headers, page_size=200, page=3)
    assert page["total"] == 400 * len(CODES) and len(page["items"]) == 200
    assert client.get(HISTORY, headers=t.admin.headers, params={"page_size": 201}).status_code == 422
    window = _history(
        client,
        t.admin.headers,
        executed_from=(now - timedelta(minutes=9, seconds=30)).isoformat(),
        executed_to=now.isoformat(),
        check_code="GPS_CLOCK_SUSPECT",
    )
    assert window["total"] == 9
    monkeypatch.setattr(export, "MAX_ROWS", 1000)
    resp = client.get(f"{HISTORY}/export", headers=t.admin.headers)
    assert resp.status_code == 200
    assert (resp.headers["X-Export-Rows"], resp.headers["X-Export-Truncated"]) == ("1000", "true")
    assert len(resp.content.decode("utf-8-sig").splitlines()) == 1001
    assert time.monotonic() - started < 20
    events = client.get(
        f"{API}/audit-events", headers=t.admin.headers, params={"action": "data_quality.history.export"}
    ).json()["items"]
    assert events[0]["after_data"]["rows"] == 1000 and events[0]["after_data"]["truncated"] is True


def test_export_csv_contents_and_safety(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1")
    run = _run(client, t.admin.headers, site_id=str(t.sites["S1"]))
    resp = client.get(
        f"{HISTORY}/export", headers=t.admin.headers, params={"check_code": "VEHICLE_WITHOUT_RATED_PAYLOAD"}
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.headers["content-disposition"].startswith('attachment; filename="qualite-donnees-historique-')
    assert resp.headers["cache-control"] == "no-store"
    assert resp.content.startswith("﻿".encode())
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
    assert rows[0] == export.HEADER
    line = dict(zip(rows[0], rows[1], strict=True))
    assert line["Exécution"] == run["run_id"] and line["Résultat"] == "NON_CONFORME"
    assert (line["Données examinées"], line["Anomalies"], line["Version"]) == ("1", "1", "1")
    assert line["Périmètre"].startswith("Site ") and line["Provenance"].startswith("vehicle")
    assert line["Limites"].startswith("Constat à vérifier")
    assert line["Date d'exécution (UTC)"].endswith("Z")
    # Ni compte, ni adresse, ni identifiant de personne.
    assert str(t.admin.user_id) not in resp.text and "@" not in resp.text
    event = client.get(
        f"{API}/audit-events", headers=t.admin.headers, params={"action": "data_quality.history.export"}
    ).json()["items"][0]
    assert event["after_data"]["check_code"] == "VEHICLE_WITHOUT_RATED_PAYLOAD"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("=1+1", '"\'=1+1"'),
        ("+33", '"\'+33"'),
        ("-x", '"\'-x"'),
        ("@SUM(A1)", '"\'@SUM(A1)"'),
        ("\tcmd", '"\'\tcmd"'),
        ("\rcmd", '"\'\rcmd"'),
        ("  =x", '"\'  =x"'),
        ("-12", '"-12"'),
        ("3,5", '"3,5"'),
        ('dit "oui"; non', '"dit ""oui""; non"'),
        ("ligne\nsuivante", '"ligne\nsuivante"'),
        (None, '""'),
        (True, '"oui"'),
        (0, '"0"'),
    ],
)
def test_cells_neutralise_formulas_and_escape_specials(value: object, expected: str) -> None:
    assert export.cell(value) == expected


# --- Migration ----------------------------------------------------------------------------------------

_FINGERPRINT = (
    "SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {table} t WHERE tenant_id = :t"
)


def _fingerprints(tenant_id: uuid.UUID) -> dict[str, str]:
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    try:
        with engine.connect() as conn:
            prints = {}
            for table in ("vehicle", "site", "user_account", "audit_event", "idempotency_record"):
                conn.execute(text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
                prints[table] = conn.execute(
                    text(_FINGERPRINT.format(table=table)), {"t": tenant_id}
                ).scalar_one()
            conn.rollback()
            return prints
    finally:
        engine.dispose()


def test_migration_round_trip_preserves_existing_data(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    _vehicle(client, t, "S1")
    _run(client, t.admin.headers)
    before = _fingerprints(t.tenant_id)
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0110")
    assert _history(client, t.admin.headers)["total"] == len(CODES)
    command.downgrade(_alembic_config(), "0110")
    command.upgrade(_alembic_config(), "head")
    assert _fingerprints(t.tenant_id) == before
    # L'historique, détruit par le retour arrière autorisé en test, repart vide et fonctionne.
    assert _history(client, t.admin.headers)["total"] == 0
    assert _run(client, t.admin.headers)["outcome"] == "COMPLETE"
