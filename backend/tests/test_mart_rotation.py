"""Fait des rotations (FINAL99 P12-12, migration 0121, vue `mart_rotation`) sur PostgreSQL réel.

Réconciliation à trois termes, sur jeu fictif : API `/analytics/rotations` = lignes de la vue (lues sous le
contexte de la société) = écrans sources (`/dispatch-indicators/cycles` : rotations, médiane, quartiles,
rotations inhabituelles et leurs étapes, cycles écartés ; `/dispatch-indicators` : rotations, temps de cycle
moyen, cycles courts) et fait production de 0116 (mêmes rotations, même somme de cycles). Une ligne par
rotation (aucun double compte, même avec une pesée corrigée), jour local du site autour de minuit, isolation
(vue `security_invoker`, aucune ligne sans contexte ni d'une autre société), droits par site et IDOR (404),
permission absente (403), export CSV journalisé sans identifiant technique, aller-retour de migration.
"""

import math
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch.cycle_statistics import IQR_FACTOR, MEDIAN_FACTOR, MINIMUM_ROTATIONS
from app.marts import service
from tests.conftest import API, Api
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_cycle_statistics import _route
from tests.test_data_marts import CONAKRY, _completed_rotations, _local_bounds, _rows, _world
from tests.test_dispatch import _assignment, _mission, _refs
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_weighing import _correction, _ticket, _weighbridge

URL = f"{API}/analytics/rotations"
EXPORT = f"{URL}/export"
LABELS = {"site_code", "fleet_number", "material_code", "origin_code", "destination_code"}


def _all(client: TestClient, headers: dict[str, str], **params: object) -> list[dict[str, Any]]:
    resp = client.get(URL, headers=headers, params={"page_size": 200, **params})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == len(body["items"]), "jeu de test plus grand qu'une page"
    return list(body["items"])


def _view(tenant: uuid.UUID, first: date, last: date) -> list[Any]:
    return _rows(tenant, "SELECT * FROM mart_rotation WHERE day BETWEEN :a AND :b", a=first, b=last)


def _same(api_rows: list[dict[str, Any]], view_rows: list[Any]) -> None:
    """Chaque ligne de l'API est la ligne de la vue, champ pour champ (hors libellés de dimension)."""
    assert len(api_rows) == len(view_rows)
    by_id = {str(r["rotation_id"]): r for r in view_rows}
    assert len(by_id) == len(view_rows)
    for row in api_rows:
        view = by_id[row["rotation_id"]]
        for name, value in row.items():
            if name in LABELS:
                continue
            expected = view[name]
            if expected is None:
                assert value is None, name
            elif isinstance(expected, Decimal):
                assert Decimal(value) == expected, (name, row)
            elif isinstance(expected, datetime):
                assert datetime.fromisoformat(value) == expected, name
            elif isinstance(expected, uuid.UUID | date):
                assert value == str(expected), name
            else:
                assert value == expected, name


def _percentile(values: list[Decimal], p: float) -> float:
    """`percentile_cont` de PostgreSQL (interpolation linéaire), comme `cycle_statistics`."""
    ordered = sorted(float(v) for v in values)
    k = (len(ordered) - 1) * p
    low, high = math.floor(k), math.ceil(k)
    return ordered[low] + (ordered[high] - ordered[low]) * (k - low)


def _round(value: Decimal) -> int:
    return round(float(value))


# --- Sécurité de la vue ------------------------------------------------------------------------------------


def test_view_runs_with_the_caller_rls_is_read_only_and_empty_without_context(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    owner = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with owner.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT c.relkind, c.reloptions,"
                    " has_table_privilege('mf_app', c.oid, 'SELECT') AS sel,"
                    " has_table_privilege('mf_app', c.oid, 'INSERT')"
                    " OR has_table_privilege('mf_app', c.oid, 'UPDATE')"
                    " OR has_table_privilege('mf_app', c.oid, 'DELETE') AS write,"
                    " has_table_privilege('public', c.oid, 'SELECT') AS public_sel"
                    " FROM pg_class c WHERE c.oid = to_regclass('public.mart_rotation')"
                )
            ).one()
    finally:
        owner.dispose()
    # Vue ordinaire (jamais matérialisée : pas de RLS sur une vue matérialisée), invocateur, lecture seule.
    assert row.relkind == "v"
    assert "security_invoker=true" in (row.reloptions or [])
    assert (row.sel, row.write, row.public_sel) == (True, False, False)
    _route(client, w, [30, 31])
    assert _rows(None, "SELECT count(*) AS n FROM mart_rotation")[0]["n"] == 0
    assert _rows(w.t.tenant_id, "SELECT count(*) AS n FROM mart_rotation")[0]["n"] == 2
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        with pytest.raises(DBAPIError, match=r"permission denied|cannot delete from view"):
            db.execute(text("DELETE FROM mart_rotation"))
        db.rollback()


# --- Réconciliation avec les écrans des cycles et du dispatch ---------------------------------------------


def test_rotations_reconcile_with_cycle_statistics_and_dispatch_indicators(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    # Trajet 1 : 11 rotations plausibles (médiane 30 min, une à 240 min), 2 trop courtes (2 et 3 min).
    _route(client, w, [26, 27, 28, 29, 29, 30, 31, 31, 32, 33, 240, 2, 3])
    _route(client, w, [90] * 12, site="S2")
    other = _world(client, api)
    _route(client, other, [30] * 3)

    first, last = date(2026, 12, 1), date(2026, 12, 7)
    start, end = _local_bounds(first, last, CONAKRY)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    resp = client.get(URL, headers=w.ops.headers, params={**period, "page_size": 200})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    items = body["items"]
    view = _view(w.t.tenant_id, first, last)
    _same(items, view)
    assert len(view) == 25 and {r["rule_version"] for r in view} == {"mart-rotation-1"}
    threshold = Decimal(body["short_cycle_threshold_seconds"])
    assert threshold == service.short_cycle_threshold()
    gap = next(r for r in items if Decimal(r["cycle_seconds"]) == 14_400)
    assert [Decimal(gap[k]) for k in ("loading_seconds", "haul_seconds", "unloading_seconds")] == [
        60,
        14_280,
        60,
    ]

    screen = client.get(
        f"{API}/dispatch-indicators/cycles",
        headers=w.ops.headers,
        params={"period_start": start.isoformat(), "period_end": end.isoformat()},
    ).json()
    routes: dict[tuple[str, str, str], list[Decimal]] = defaultdict(list)
    excluded = 0
    for r in items:
        cycle = Decimal(r["cycle_seconds"])
        if cycle < threshold:
            excluded += 1
            continue
        routes[(r["site_id"], r["origin_location_id"], r["destination_location_id"])].append(cycle)
    assert screen["excluded_short"] == excluded == 2
    expected_routes = {}
    unusual_total = 0
    for key, cycles in routes.items():
        q1, q2, q3 = (_percentile(cycles, p) for p in (0.25, 0.5, 0.75))
        enough = len(cycles) >= MINIMUM_ROTATIONS
        unusual = sum(1 for c in cycles if c > q3 + IQR_FACTOR * (q3 - q1) and c > MEDIAN_FACTOR * q2)
        unusual_total += unusual if enough else 0
        expected_routes[key] = (
            len(cycles),
            round(q2) if enough else None,
            round(q1) if enough else None,
            round(q3) if enough else None,
            unusual if enough else None,
        )
    assert {
        (r["site_id"], r["origin_location_id"], r["destination_location_id"]): (
            r["rotations"],
            r["median_seconds"],
            r["lower_quartile_seconds"],
            r["upper_quartile_seconds"],
            r["unusual_rotations"],
        )
        for r in screen["routes"]
    } == expected_routes
    assert screen["unusual_total"] == unusual_total == 1
    # Rotation inhabituelle de l'écran = ligne du fait, étapes comprises.
    (shown,) = screen["unusual"]
    fact = next(
        r for r in items if (r["mission_id"], r["sequence"]) == (shown["mission_id"], shown["sequence"])
    )
    assert shown["duration_seconds"] == _round(Decimal(fact["cycle_seconds"])) == 14_400
    for stage in ("loading_seconds", "haul_seconds", "unloading_seconds"):
        assert shown[stage] == _round(Decimal(fact[stage])), stage

    # Écran dispatch : rotations, temps de cycle moyen et cycles courts par (site, matière).
    indicators = client.get(
        f"{API}/dispatch-indicators",
        headers=w.ops.headers,
        params={"period_start": start.isoformat(), "period_end": end.isoformat()},
    ).json()["rows"]
    min_cycle = Decimal(str(get_settings().rotation_min_cycle.total_seconds()))
    acc: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for r in items:
        acc[(r["site_id"], r["material_id"])].append(Decimal(r["cycle_seconds"]))
    assert {
        key: (len(c), round(float(sum(c)) / len(c)), sum(1 for x in c if x < min_cycle))
        for key, c in acc.items()
    } == {
        (r["site_id"], r["material_id"]): (
            r["rotations_completed"],
            r["avg_cycle_seconds"],
            r["short_cycles"],
        )
        for r in indicators
    }
    # Autre société : ses seules lignes, dans les deux sens.
    assert (
        _rows(
            w.t.tenant_id, "SELECT count(*) AS n FROM mart_rotation WHERE tenant_id <> :t", t=w.t.tenant_id
        )[0]["n"]
        == 0
    )
    foreign = _all(client, other.ops.headers, **period)
    assert len(foreign) == 3 and {r["site_id"] for r in foreign} == {str(other.t.sites["S1"])}


# --- Jour local et minuit ----------------------------------------------------------------------------------


def _insert(w: World, mission: str, stops: list[datetime]) -> None:  # noqa: F811
    """Rotations terminées de 30 min (chargement 1 min, vidage 1 min), déchargées aux instants donnés."""
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text(
                "INSERT INTO rotation (tenant_id, mission_id, sequence, vehicle_id, driver_id, "
                "loading_started_at, loaded_at, unloading_started_at, unloaded_at, status) "
                "SELECT tenant_id, mission_id, :sequence, vehicle_id, driver_id, "
                "CAST(:stop AS timestamptz) - interval '30 minutes', "
                "CAST(:stop AS timestamptz) - interval '29 minutes', "
                "CAST(:stop AS timestamptz) - interval '1 minute', :stop, 'COMPLETED' "
                "FROM mission WHERE mission_id = :mission"
            ),
            [
                {"mission": uuid.UUID(mission), "sequence": 200 + i, "stop": stop}
                for i, stop in enumerate(stops)
            ],
        )
        db.commit()


def test_local_day_around_midnight_and_period_windows(client: TestClient, w: World) -> None:  # noqa: F811
    mission = _mission(client, w, _assignment(client, w), _refs(client, w)).json()["mission_id"]
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text("UPDATE site SET timezone = 'Africa/Lagos' WHERE site_id = :s"), {"s": w.t.sites["S1"]}
        )
        db.commit()
    lagos_midnight = datetime(2026, 12, 3, 23, tzinfo=UTC)  # 4 déc. 00:00 à Lagos (UTC+1, sans heure d'été)
    a, b, c = lagos_midnight - timedelta(seconds=1), lagos_midnight, datetime(2026, 12, 4, 22, 30, tzinfo=UTC)
    _insert(w, mission, [a, b, c])

    def stops(first: str, last: str) -> list[datetime]:
        return [
            datetime.fromisoformat(r["unloaded_at"])
            for r in _all(client, w.ops.headers, **{"from": first, "to": last})
        ]

    # 23:59:59 local le 3 → jour 3 ; 00:00:00 local le 4 (encore le 3 en UTC) → jour 4.
    assert stops("2026-12-03", "2026-12-03") == [a]
    assert stops("2026-12-04", "2026-12-04") == [b, c]
    both = stops("2026-12-03", "2026-12-04")
    assert both == [a, b, c] and len(set(both)) == 3  # jours contigus : ni trou ni double compte
    assert [r["day"] for r in _all(client, w.ops.headers, **{"from": "2026-12-04", "to": "2026-12-04"})] == [
        "2026-12-04",
        "2026-12-04",
    ]

    def screen(first: date, last: date, tz: Any) -> int:
        start, end = _local_bounds(first, last, tz)
        body = client.get(
            f"{API}/dispatch-indicators/cycles",
            headers=w.ops.headers,
            params={"period_start": start.isoformat(), "period_end": end.isoformat()},
        ).json()
        return sum(r["rotations"] for r in body["routes"])

    lagos = ZoneInfo("Africa/Lagos")
    # Période alignée sur les minuits LOCAUX du site : même compte que le fait.
    assert screen(date(2026, 12, 4), date(2026, 12, 4), lagos) == 2
    assert screen(date(2026, 12, 3), date(2026, 12, 4), lagos) == 3
    # Alignée sur les minuits UTC : la rotation de 00:00 locale bascule de jour (écart attendu, documenté).
    assert screen(date(2026, 12, 4), date(2026, 12, 4), UTC) == 1


# --- API : une ligne par rotation, droits, IDOR, export ----------------------------------------------------


def test_api_one_row_per_rotation_scope_idor_and_csv(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    refs = _refs(client, w)
    bridge = _weighbridge(client, w)
    truck, (r1, r2) = _completed_rotations(client, w, refs, 2)
    # Deux pesées sur r1 (l'original annulé, le correctif) et une en attente sur r2 : aucun double compte.
    original = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(r1, bridge))
    assert original.status_code == 201, original.text
    fixed = client.post(
        f"{API}/weighing-tickets/{original.json()['weighing_ticket_id']}/correct",
        headers=w.ops.headers,
        json=_correction(original.json(), tare_kg=20_000),
    )
    assert fixed.status_code == 201, fixed.text
    degraded = client.post(
        f"{API}/weighing-tickets",
        headers=w.ops.headers,
        json=_ticket(r2, bridge, source="MANUAL_DEGRADED", degraded_reason="WEIGHBRIDGE_DOWN"),
    )
    assert degraded.status_code == 201, degraded.text
    other = _world(client, api)
    other_truck, _ = _completed_rotations(client, other, _refs(client, other), 1)

    today = datetime.now(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    resp = client.get(URL, headers=w.ops.headers, params={**period, "page_size": 200})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    items = body["items"]
    view = _view(w.t.tenant_id, first, last)
    _same(items, view)
    assert sorted(r["rotation_id"] for r in items) == sorted([r1, r2])
    assert {r["site_code"] for r in items} == {"S1"} and {r["vehicle_id"] for r in items} == {truck}
    assert all(
        r["fleet_number"] and r["material_code"] and r["origin_code"] and r["destination_code"] for r in items
    )
    # Même rotations et même somme de cycles que le fait production de 0116, par (site, jour, matière).
    production = _rows(
        w.t.tenant_id, "SELECT * FROM mart_site_production_day WHERE day BETWEEN :a AND :b", a=first, b=last
    )
    grouped: dict[tuple[Any, Any, Any], list[Decimal]] = defaultdict(list)
    for r in view:
        grouped[(r["site_id"], r["day"], r["material_id"])].append(r["cycle_seconds"])
    assert {k: (len(v), sum(v)) for k, v in grouped.items()} == {
        (p["site_id"], p["day"], p["material_id"]): (p["rotations_completed"], p["cycle_seconds_total"])
        for p in production
    }
    assert body["provenance"] == {
        "source": "mart_rotation",
        "source_kind": "VIEW",
        "migration": "0121",
        "rule_version": "mart-rotation-1",
        "source_tables": ["rotation", "mission", "site", "tenant"],
        "reconciles_with": "GET /dispatch-indicators/cycles",
        "grain": "rotation terminée (une ligne par rotation)",
        "day_basis": "jour local du déchargement, site et trajet (origine, destination) de la mission",
    }
    fresh = body["freshness"]
    assert fresh["materialized"] is False and fresh["last_source_at"] is not None
    assert body["limits"]

    # Pagination : pages successives = lecture complète.
    pages = []
    for number in (1, 2):
        page = client.get(
            URL, headers=w.ops.headers, params={**period, "page": number, "page_size": 1}
        ).json()
        assert page["total"] == 2
        pages += page["items"]
    assert pages == items
    # Filtres dans le périmètre.
    assert _all(client, w.ops.headers, **period, vehicle_id=truck) == items
    assert _all(client, w.ops.headers, **period, material_id=items[0]["material_id"]) == items
    assert _all(client, w.ops.headers, **period, site_id=str(w.t.sites["S2"])) == []
    # Droits par site : dispatcher S1 voit tout ; rôle limité à S2 : rien, et S1 ou l'engin → 404.
    assert _all(client, w.dispatcher.headers, **period) == items
    s2 = api.user(w.t, "OPS_MANAGER", "SITE", "S2")
    assert _all(client, s2.headers, **period) == []
    for params in ({"site_id": str(w.t.sites["S1"])}, {"vehicle_id": truck}):
        for path in (URL, EXPORT):
            denied = client.get(path, headers=s2.headers, params={**period, **params})
            assert denied.status_code == 404, (path, params)
    # Autre société : ses seules lignes ; site, engin, matière de A → 404 (comme absents).
    foreign = _all(client, other.ops.headers, **period)
    assert {r["vehicle_id"] for r in foreign} == {other_truck}
    for params in (
        {"site_id": str(w.t.sites["S1"])},
        {"vehicle_id": truck},
        {"material_id": items[0]["material_id"]},
        {"site_id": str(uuid.uuid4())},
    ):
        for path in (URL, EXPORT):
            denied = client.get(path, headers=other.ops.headers, params={**period, **params})
            assert denied.status_code == 404 and denied.json()["code"] == "NOT_FOUND", (path, params)
    # Permission absente → 403.
    for headers in (w.hr.headers, w.t.admin.headers):
        for path in (URL, EXPORT):
            denied = client.get(path, headers=headers, params=period)
            assert denied.status_code == 403 and denied.json()["code"] == "PERMISSION_DENIED", path
    # Bornes.
    for query in ({"from": "2026-03-02", "to": "2026-03-01"}, {"from": "2026-01-01", "to": "2027-01-02"}):
        assert client.get(URL, headers=w.ops.headers, params=query).status_code == 422, query

    # Export CSV : mêmes lignes, codes au lieu des identifiants, instants en UTC, journalisé.
    resp = client.get(EXPORT, headers=w.ops.headers, params=period)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.headers["X-Export-Rows"] == "2" and resp.headers["X-Export-Truncated"] == "false"
    assert resp.headers["X-Rule-Version"] == "mart-rotation-1" and resp.headers["X-Source"] == "mart_rotation"
    csv = resp.content.decode("utf-8")
    assert csv.startswith("﻿")
    lines = csv.lstrip("﻿").splitlines()
    assert lines[0].split(";") == [
        f'"{c}"'
        for c in (
            "day",
            "site_code",
            "unloaded_at",
            "sequence",
            "origin_code",
            "destination_code",
            "fleet_number",
            "material_code",
            "cycle_seconds",
            "loading_seconds",
            "haul_seconds",
            "unloading_seconds",
            "rule_version",
        )
    ]
    assert len(lines) == 3
    for secret in (truck, r1, r2, items[0]["mission_id"], str(w.t.sites["S1"]), str(w.ops.user_id)):
        assert secret not in csv
    assert all(line.split(";")[2].strip('"').endswith("Z") for line in lines[1:])
    cycle_col = lines[0].split(";").index('"cycle_seconds"')
    assert sum(Decimal(line.split(";")[cycle_col].strip('"')) for line in lines[1:]) == sum(
        r["cycle_seconds"] for r in view
    )
    events = client.get(
        f"{API}/audit-events", headers=w.t.admin.headers, params={"action": service.AUDIT_ACTION}
    ).json()["items"]
    assert len(events) == 1 and events[0]["after_data"]["fact"] == "rotations"
    assert (
        events[0]["after_data"]["rows"] == 2 and events[0]["after_data"]["rule_version"] == "mart-rotation-1"
    )


# --- Migration ---------------------------------------------------------------------------------------------


def test_migration_aller_retour() -> None:
    previous = ScriptDirectory.from_config(_alembic_config()).get_revision("0121").down_revision
    assert isinstance(previous, str)
    command.downgrade(_alembic_config(), previous)
    owner = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT to_regclass('public.mart_rotation')")) is None
            # Les vues de 0116 restent en place.
            assert conn.scalar(text("SELECT to_regclass('public.mart_site_production_day')")) is not None
    finally:
        owner.dispose()
    command.upgrade(_alembic_config(), "head")
    assert _rows(None, "SELECT count(*) AS n FROM mart_rotation")[0]["n"] == 0
