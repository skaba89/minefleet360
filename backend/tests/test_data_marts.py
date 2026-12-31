"""Data marts industriels (FINAL99 P9-07, migration 0116) sur PostgreSQL réel.

Pour chaque fait, test de RÉCONCILIATION : sur un jeu fictif, la somme des lignes journalières sur des jours
locaux entiers égale le calcul du module source pour la même période (indicateurs dispatch et
`measured_loads`, tableau de bord carburant, fiabilité). Isolation : vues `security_invoker`, aucune ligne
d'une autre société, aucune ligne sans contexte, `mf_app` en lecture seule. Commande CLI, aller-retour de
migration.
"""

import contextlib
import io
import json
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from alembic import command
from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch.contracts import measured_loads
from app.marts.cli import read_tenant
from tests.conftest import API, Api, TenantFixture
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_fuel_pumps import _assigned_vehicle_and_driver, _tank
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_maintenance import _act, _report
from tests.test_maintenance_reliability import _backdate, _closed_order
from tests.test_weighing import _correction, _ticket, _weighbridge

VIEWS = (
    "mart_dim_site",
    "mart_dim_vehicle",
    "mart_dim_material",
    "mart_site_production_day",
    "mart_vehicle_fuel_day",
    "mart_vehicle_maintenance_day",
)
FACTS = ("mart_site_production_day", "mart_vehicle_fuel_day", "mart_vehicle_maintenance_day")
CONAKRY = ZoneInfo("Africa/Conakry")


def _world(client: TestClient, api: Api) -> World:
    t = api.tenant()
    cats = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()
    return World(
        t,
        api.user(t, "OPS_MANAGER"),
        api.user(t, "HR"),
        api.user(t, "DISPATCHER", "SITE", "S1"),
        {c["code"]: c["vehicle_category_id"] for c in cats},
    )


def _rows(tenant: uuid.UUID | None, sql: str, **params: object) -> list[Any]:
    """Lecture sous le rôle applicatif, avec le contexte de `tenant` (aucun contexte si None)."""
    with new_session() as db:
        if tenant is not None:
            set_tenant_context(db, tenant)
        rows = list(db.execute(text(sql), params).mappings().all())
        db.rollback()
        return rows


def _local_bounds(first: date, last: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """[minuit local du premier jour, minuit local du lendemain du dernier jour[ : jours locaux entiers."""
    return (
        datetime.combine(first, time.min, tz).astimezone(UTC),
        datetime.combine(last + timedelta(days=1), time.min, tz).astimezone(UTC),
    )


def _foreign_rows(tenant: uuid.UUID) -> dict[str, int]:
    """Lignes d'une AUTRE société visibles sous le contexte de `tenant`, par vue (attendu : aucune)."""
    out = {}
    for view in VIEWS:
        out[view] = _rows(tenant, f"SELECT count(*) AS n FROM {view} WHERE tenant_id <> :t", t=tenant)[0]["n"]  # noqa: S608
    out["availability"] = _rows(
        tenant,
        "SELECT count(*) AS n FROM app.mart_vehicle_availability_day('2026-01-01', '2026-01-10')"
        " WHERE tenant_id <> :t",
        t=tenant,
    )[0]["n"]
    return out


# --- Sécurité --------------------------------------------------------------------------------------------


def test_views_run_with_the_caller_rls_and_are_read_only() -> None:
    owner = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with owner.connect() as conn:
            for view in VIEWS:
                row = conn.execute(
                    text(
                        "SELECT c.relkind, c.reloptions,"
                        " has_table_privilege('mf_app', c.oid, 'SELECT') AS sel,"
                        " has_table_privilege('mf_app', c.oid, 'INSERT')"
                        " OR has_table_privilege('mf_app', c.oid, 'UPDATE')"
                        " OR has_table_privilege('mf_app', c.oid, 'DELETE') AS write,"
                        " has_table_privilege('public', c.oid, 'SELECT') AS public_sel"
                        " FROM pg_class c WHERE c.oid = to_regclass(:v)"
                    ),
                    {"v": f"public.{view}"},
                ).one()
                # Vue ordinaire (jamais matérialisée : pas de RLS sur une vue matérialisée), invocateur.
                assert row.relkind == "v", view
                assert "security_invoker=true" in (row.reloptions or []), view
                assert (row.sel, row.write, row.public_sel) == (True, False, False), view
            for signature in ("date, date", "date, date, uuid"):  # 0116, et filtre engin de 0123
                function = conn.execute(
                    text(
                        "SELECT prosecdef, has_function_privilege('public', oid, 'EXECUTE') AS public_exec,"
                        " has_function_privilege('mf_app', oid, 'EXECUTE') AS app_exec"
                        " FROM pg_proc WHERE oid = to_regprocedure(:f)"
                    ),
                    {"f": f"app.mart_vehicle_availability_day({signature})"},
                ).one()
                assert (function.prosecdef, function.public_exec, function.app_exec) == (False, False, True)
    finally:
        owner.dispose()


def test_no_row_without_tenant_context_and_no_write_through_views(client: TestClient, w: World) -> None:  # noqa: F811
    _vehicle(client, w)
    for view in VIEWS:
        assert _rows(None, f"SELECT count(*) AS n FROM {view}")[0]["n"] == 0, view  # noqa: S608
    assert _rows(None, "SELECT * FROM app.mart_vehicle_availability_day('2026-01-01', '2026-01-02')") == []
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        assert db.execute(text("SELECT count(*) FROM mart_dim_vehicle")).scalar_one() == 1
        with pytest.raises(ProgrammingError, match="permission denied"):
            # Seule vue à table unique, donc la seule que PostgreSQL rendrait modifiable : droit refusé.
            db.execute(text("UPDATE mart_dim_material SET name = 'X'"))
        db.rollback()
    with new_session() as db, pytest.raises(DBAPIError, match="366 jours"):
        set_tenant_context(db, w.t.tenant_id)
        db.execute(text("SELECT * FROM app.mart_vehicle_availability_day('2026-01-01', '2027-01-02')")).all()


# --- Production pesée -------------------------------------------------------------------------------------


def _completed_rotations(
    client: TestClient,
    w: World,  # noqa: F811
    refs: dict[str, str],
    count: int,
) -> tuple[str, list[str]]:
    assignment = _assignment(client, w)
    mid = _mission(client, w, assignment, refs).json()["mission_id"]
    assert _event(client, w, mid, "DEPARTED").status_code == 200
    for _ in range(count):
        for event in ("ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "UNLOADED"):
            assert _event(client, w, mid, event).status_code == 200, event
    rotations = client.get(f"{API}/missions/{mid}", headers=w.ops.headers).json()["rotations"]
    return assignment["vehicle_id"], [r["rotation_id"] for r in rotations]


def test_production_reconciles_with_dispatch_indicators(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    refs = _refs(client, w)
    bridge = _weighbridge(client, w)
    truck, (r1, r2) = _completed_rotations(client, w, refs, 2)
    other_truck, _ = _completed_rotations(client, w, refs, 1)  # rotation terminée, jamais pesée
    original = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(r1, bridge))
    assert original.status_code == 201, original.text
    # Correction : l'original est annulé, le correctif seul compte (34 t → 32 t).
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
    assert degraded.status_code == 201 and degraded.json()["status"] == "PENDING_APPROVAL"
    # Une autre société produit aussi : rien ne doit fuir.
    other = _world(client, api)
    _, (foreign,) = _completed_rotations(client, other, _refs(client, other), 1)
    foreign_bridge = _weighbridge(client, other)
    assert (
        client.post(
            f"{API}/weighing-tickets", headers=other.ops.headers, json=_ticket(foreign, foreign_bridge)
        ).status_code
        == 201
    )

    today = datetime.now(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    start, end = _local_bounds(first, last, CONAKRY)

    def compare() -> dict[str, int]:
        api_rows = client.get(
            f"{API}/dispatch-indicators",
            headers=w.ops.headers,
            params={"period_start": start.isoformat(), "period_end": end.isoformat()},
        )
        assert api_rows.status_code == 200, api_rows.text
        mart = _rows(
            w.t.tenant_id,
            "SELECT * FROM mart_site_production_day WHERE day BETWEEN :a AND :b",
            a=first,
            b=last,
        )
        assert {r["rule_version"] for r in mart} == {"mart-production-1"}
        expected: dict[tuple[str, str], dict[str, int]] = {}
        for row in api_rows.json()["rows"]:
            expected[(row["site_id"], row["material_id"])] = {
                "rotations": row["rotations_completed"],
                "measured_kg": row["measured_net_kg"],
                "measured": row["measured_rotations"],
                "pending_kg": row["pending_net_kg"],
                "pending": row["pending_rotations"],
                "overload": row["overload_tickets"],
                "avg_cycle": row["avg_cycle_seconds"],
            }
        got: dict[tuple[str, str], dict[str, Any]] = defaultdict(lambda: defaultdict(int))
        for r in mart:
            g = got[(str(r["site_id"]), str(r["material_id"]))]
            g["rotations"] += r["rotations_completed"]
            g["measured_kg"] += r["measured_net_kg"]
            g["measured"] += r["measured_rotations"]
            g["pending_kg"] += r["pending_net_kg"]
            g["pending"] += r["pending_rotations"]
            g["overload"] += r["overload_tickets"]
            g["cycle"] += r["cycle_seconds_total"]
            g["unweighed"] += r["unweighed_rotations"]
        for g in got.values():
            g["avg_cycle"] = round(g.pop("cycle") / g["rotations"])
        unweighed = sum(g.pop("unweighed") for g in got.values())
        assert {k: dict(v) for k, v in got.items()} == expected
        # Même tonnage que le contrat public utilisé par la fiabilité et le coût complet.
        with new_session() as db:
            set_tenant_context(db, w.t.tenant_id)
            loads = measured_loads(db, [uuid.UUID(truck), uuid.UUID(other_truck)], start, end)
        assert sum(load.net_kg for ls in loads.values() for load in ls if load.valid) == sum(
            g["measured_kg"] for g in got.values()
        )
        return {"measured_kg": sum(g["measured_kg"] for g in got.values()), "unweighed": unweighed}

    assert compare() == {"measured_kg": 32_000, "unweighed": 1}
    approver = api.user(w.t, "OPS_MANAGER")
    approved = client.post(
        f"{API}/weighing-tickets/{degraded.json()['weighing_ticket_id']}/approve",
        headers=approver.headers,
        json={},
    )
    assert approved.status_code == 200, approved.text
    assert compare() == {"measured_kg": 66_000, "unweighed": 1}
    assert _foreign_rows(w.t.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)
    assert _foreign_rows(other.t.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)
    assert len(_rows(other.t.tenant_id, "SELECT * FROM mart_site_production_day")) == 1


def test_production_day_is_the_local_day_of_the_site(client: TestClient, w: World) -> None:  # noqa: F811
    refs = _refs(client, w)
    _completed_rotations(client, w, refs, 1)
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text("UPDATE site SET timezone = 'Pacific/Kiritimati' WHERE site_id = :s"), {"s": w.t.sites["S1"]}
        )
        db.execute(
            text(
                "UPDATE rotation SET loading_started_at = '2026-03-10T22:00:00Z',"
                " loaded_at = '2026-03-10T22:30:00Z',"
                " unloading_started_at = '2026-03-10T23:00:00Z', unloaded_at = '2026-03-10T23:30:00Z'"
                " WHERE status = 'COMPLETED'"
            )
        )
        db.commit()
    days = _rows(w.t.tenant_id, "SELECT day FROM mart_site_production_day")
    # 23 h 30 UTC le 10 = 13 h 30 le 11 à UTC+14 : le jour est celui du site, pas le jour UTC.
    assert [r["day"] for r in days] == [date(2026, 3, 11)]


# --- Carburant --------------------------------------------------------------------------------------------


def _fuel_issue(
    client: TestClient,
    ops: dict[str, str],
    tank: str,
    vehicle: str,
    driver: str,
    meter_kind: str | None,
    liters: str,
    at: datetime,
    meter: str,
    **extra: object,
) -> str:
    body: dict[str, object] = {
        "fuel_tank_id": tank,
        "vehicle_id": vehicle,
        "driver_id": driver,
        "liters": liters,
        "requested_at": at.isoformat(),
        **extra,
    }
    if meter_kind is not None:
        body.update({"meter_kind": meter_kind, "meter_value": meter})
    resp = client.post(f"{API}/fuel/issues", headers=ops, json=body)
    assert resp.status_code == 201, resp.text
    return str(resp.json()["fuel_issue_id"])


def _fuel_tenant(client: TestClient, api: Api, now: datetime) -> tuple[TenantFixture, str, dict[str, str]]:
    tenant = api.tenant(sites=("MINE", "PORT"))
    tank = _tank(client, tenant.admin.headers, tenant.sites["MINE"])
    receipt = client.post(
        f"{API}/fuel/tanks/{tank['fuel_tank_id']}/receipts",
        headers=tenant.admin.headers,
        json={
            "liters": "500.000",
            "reference": "BL-MART-001",
            "occurred_at": (now - timedelta(hours=5)).isoformat(),
        },
    )
    assert receipt.status_code == 201, receipt.text
    ops, vehicle, driver, meter_kind = _assigned_vehicle_and_driver(client, api, tenant)
    tank_id = str(tank["fuel_tank_id"])
    ids = [
        _fuel_issue(
            client, ops, tank_id, vehicle, driver, meter_kind, liters, now - timedelta(hours=h), meter, **x
        )
        for liters, h, meter, x in (
            ("80.000", 4, "100.0", {}),
            ("30.000", 3, "110.0", {"full_tank": True}),
            ("20.000", 2, "120.0", {}),
            ("15.000", 1, "130.0", {}),
        )
    ]
    decide = f"{API}/fuel/issues/{{}}/decision"
    for issue, body in (
        (ids[0], {"decision": "APPROVED"}),
        (ids[1], {"decision": "APPROVED"}),
        (ids[2], {"decision": "REJECTED", "reason_code": "INVALID_QUANTITY"}),
    ):
        resp = client.post(decide.format(issue), headers=tenant.admin.headers, json=body)
        assert resp.status_code == 200, resp.text
    return tenant, vehicle, ops


def test_fuel_reconciles_with_the_fuel_dashboard(client: TestClient, api: Api) -> None:
    now = datetime.now(UTC)
    tenant, vehicle, _ = _fuel_tenant(client, api, now)
    other, _, _ = _fuel_tenant(client, api, now)
    today = now.astimezone(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    start, end = _local_bounds(first, last, CONAKRY)
    dashboard = client.get(
        f"{API}/fuel/dashboard",
        headers=tenant.admin.headers,
        params={"from": start.isoformat(), "to": end.isoformat()},
    )
    assert dashboard.status_code == 200, dashboard.text
    data = dashboard.json()
    mart = _rows(
        tenant.tenant_id, "SELECT * FROM mart_vehicle_fuel_day WHERE day BETWEEN :a AND :b", a=first, b=last
    )
    approved = sum((r["approved_liters"] for r in mart), Decimal(0))
    assert approved == Decimal(data["distributed_liters"]) == Decimal("110.000")
    by_vehicle = {row["vehicle_id"]: Decimal(row["liters"]) for row in data["vehicle_consumption"]}
    assert by_vehicle == {vehicle: approved}
    by_site = {row["site_id"]: Decimal(row["liters"]) for row in data["site_consumption"]}
    # Une ligne du mart par engin et par jour local : un même site peut porter plusieurs jours (sorties de
    # part et d'autre de minuit à Conakry quand le test tourne entre 00:00 et 04:00 UTC). Somme par site.
    mart_by_site: dict[str, Decimal] = {}
    for r in mart:
        site = str(r["site_id"])
        mart_by_site[site] = mart_by_site.get(site, Decimal(0)) + r["approved_liters"]
    assert by_site == mart_by_site
    totals = {
        key: sum(r[key] for r in mart)
        for key in (
            "issues_requested",
            "approved_issues",
            "approved_full_tank_issues",
            "rejected_issues",
            "pending_issues",
        )
    }
    assert totals == {
        "issues_requested": 4,
        "approved_issues": 2,
        "approved_full_tank_issues": 1,
        "rejected_issues": 1,
        "pending_issues": 1,
    }
    assert sum((r["pending_liters"] for r in mart), Decimal(0)) == Decimal("15.000")
    assert {r["rule_version"] for r in mart} == {"mart-fuel-1"}
    assert _foreign_rows(tenant.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)
    assert _foreign_rows(other.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)


# --- Disponibilité et maintenance --------------------------------------------------------------------------


def _order_with_parts(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
    vehicle: str,
    currency: str = "GNF",
) -> str:
    """OT non bloquant avec une sortie de pièces valorisée (2 × 100 dans `currency`), clôturé."""
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    keeper = api.user(w.t, "STOREKEEPER", "SITE", "S1")
    order = _report(client, w, vehicle)
    assert order.status_code == 201, order.text
    oid = str(order.json()["work_order_id"])
    suffix = uuid.uuid4().hex[:6].upper()
    part = client.post(
        f"{API}/parts", headers=keeper.headers, json={"code": f"P-{suffix}", "name": "Filtre", "unit": "EACH"}
    )
    store = client.post(
        f"{API}/part-stores",
        headers=keeper.headers,
        json={"site_id": str(w.t.sites["S1"]), "code": f"M-{suffix}", "name": "Atelier"},
    )
    assert part.status_code == 201 and store.status_code == 201, (part.text, store.text)
    stock = {
        "spare_part_store_id": store.json()["spare_part_store_id"],
        "spare_part_id": part.json()["spare_part_id"],
    }
    receipt = client.post(
        f"{API}/part-movements/valued-receipts",
        headers=keeper.headers,
        json={
            **stock,
            "quantity": "3.000",
            "unit_cost": "100.000000",
            "currency": currency,
            "reference": f"R-{suffix}",
        },
    )
    assert receipt.status_code == 201, receipt.text
    reservation = client.post(
        f"{API}/part-reservations",
        headers=keeper.headers,
        json={**stock, "work_order_id": oid, "quantity": "2.000", "reference": f"S-{suffix}"},
    )
    assert reservation.status_code == 201, reservation.text
    consumed = client.post(
        f"{API}/part-reservations/{reservation.json()['spare_part_reservation_id']}/consume",
        headers=keeper.headers,
    )
    assert consumed.status_code == 200, consumed.text
    for kind, who, body in (
        ("decision", chief, {"action": "APPROVE"}),
        ("decision", chief, {"action": "ASSIGN", "assigned_to": str(mechanic.user_id)}),
        ("progress", mechanic, {"action": "START"}),
        ("progress", mechanic, {"action": "SUBMIT", "work_done": "Remplacement fictif"}),
        ("decision", chief, {"action": "QC_PASS"}),
    ):
        resp = _act(client, kind, oid, who.headers, **body)
        assert resp.status_code == 200, (kind, body, resp.text)
    return oid


def test_availability_and_maintenance_reconcile_with_reliability(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    lagos = ZoneInfo("Africa/Lagos")  # UTC+1 : les jours locaux ne sont pas les jours UTC
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text("UPDATE site SET timezone = 'Africa/Lagos' WHERE site_id = :s"), {"s": w.t.sites["S1"]}
        )
        db.commit()
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    worn, overlapped, commissioned, parts = (_vehicle(client, w) for _ in range(4))
    _vehicle(client, w)  # engin sans OT : disponible toute la période
    url = f"{API}/vehicles/{commissioned}"
    version = client.get(url, headers=w.t.admin.headers).headers["ETag"]
    patched = client.patch(
        url, headers={**w.t.admin.headers, "If-Match": version}, json={"commissioned_on": "2026-01-03"}
    )
    assert patched.status_code == 200, patched.text
    plan = (
        (worn, True, 0, (10, 12, 20)),
        (worn, False, 90, (30, 40, 45)),
        (overlapped, True, 0, (10, 10, 20)),
        (overlapped, True, 0, (15, 16, 30)),
        (commissioned, True, 30, (30, 31, 60)),  # signalé avant la mise en service, découpé
        (worn, True, 0, (200, 201, 210)),  # hors période
    )
    for vehicle, blocking, minutes, times in plan:
        oid = _closed_order(client, w, vehicle, chief, mechanic, immobilize=blocking, labour_minutes=minutes)
        _backdate(w, oid, *times)
    _backdate(w, _order_with_parts(client, w, api, parts), 50, 50, 55)
    other = _world(client, api)
    foreign = _closed_order(
        client,
        other,
        _vehicle(client, other),
        api.user(other.t, "WORKSHOP_CHIEF"),
        api.user(other.t, "MECHANIC", "SITE", "S1"),
        immobilize=True,
    )
    _backdate(other, foreign, 10, 10, 50)

    first, last = date(2026, 1, 1), date(2026, 1, 5)
    start, end = _local_bounds(first, last, lagos)
    resp = client.get(
        f"{API}/maintenance/reliability",
        headers=chief.headers,
        params={"from": start.isoformat(), "to": end.isoformat()},
    )
    assert resp.status_code == 200, resp.text
    reliability = {r["vehicle_id"]: r for r in resp.json()["vehicles"]}
    availability = _rows(
        w.t.tenant_id, "SELECT * FROM app.mart_vehicle_availability_day(:a, :b)", a=first, b=last
    )
    maintenance = _rows(
        w.t.tenant_id,
        "SELECT * FROM mart_vehicle_maintenance_day WHERE day BETWEEN :a AND :b",
        a=first,
        b=last,
    )
    assert {r["rule_version"] for r in availability} == {"mart-availability-1"}
    # 0123 : la forme filtrée sur un engin rend exactement ses lignes de la forme complète, et NULL la flotte.
    for vehicle in {str(r["vehicle_id"]) for r in availability}:
        assert [
            dict(r)
            for r in _rows(
                w.t.tenant_id,
                "SELECT * FROM app.mart_vehicle_availability_day(:a, :b, CAST(:v AS uuid)) ORDER BY day",
                a=first,
                b=last,
                v=vehicle,
            )
        ] == [dict(r) for r in availability if str(r["vehicle_id"]) == vehicle], vehicle
    assert [
        dict(r)
        for r in _rows(
            w.t.tenant_id,
            "SELECT * FROM app.mart_vehicle_availability_day(:a, :b, NULL) ORDER BY day, vehicle_id",
            a=first,
            b=last,
        )
    ] == [dict(r) for r in availability]
    assert {r["rule_version"] for r in maintenance} == {"mart-maintenance-1"}
    assert len(availability) == 5 * 5  # 5 engins × 5 jours, y compris les jours sans événement

    def hours(seconds: Decimal) -> str:
        return str((Decimal(seconds) / 3600).quantize(Decimal("0.01")))

    assert set(reliability) == {str(r["vehicle_id"]) for r in availability}
    for vehicle, row in reliability.items():
        days = [r for r in availability if str(r["vehicle_id"]) == vehicle]
        service = sum((r["service_seconds"] for r in days), Decimal(0))
        down = sum((r["downtime_seconds"] for r in days), Decimal(0))
        assert hours(service) == row["service_hours"], vehicle
        assert hours(down) == row["downtime_hours"], vehicle
        assert (
            str(((service - down) * 100 / service).quantize(Decimal("0.01"))) == row["availability_percent"]
        )
        assert sum(r["failures"] for r in days) == row["failures"], vehicle
        closed = [r for r in maintenance if str(r["vehicle_id"]) == vehicle]
        corrective = sum(r["corrective_closed"] for r in closed)
        assert corrective == row["closed_corrective"], vehicle
        repair = sum((r["corrective_repair_seconds"] for r in closed), Decimal(0))
        assert (hours(repair / corrective) if corrective else None) == row["mttr_hours"], vehicle
        labour = Decimal(sum(r["labour_minutes"] for r in closed))
        assert str((labour / 60).quantize(Decimal("0.01"))) == row["labour_hours"], vehicle
        known = sum((r["parts_cost_known"] for r in closed), Decimal(0))
        assert known == Decimal(row["parts_cost_known"]), vehicle
        assert (sum(r["parts_issues_unvalued"] for r in closed) == 0) == row["parts_cost_complete"]
    # Valeurs attendues, pour que l'égalité ne soit pas vide.
    assert reliability[worn]["downtime_hours"] == "15.00" and reliability[worn]["failures"] == 2
    assert reliability[overlapped]["downtime_hours"] == "20.00"
    assert reliability[commissioned]["service_hours"] == "72.00"
    assert reliability[commissioned]["downtime_hours"] == "13.00"
    assert Decimal(reliability[parts]["parts_cost_known"]) == Decimal(200)
    assert [r["parts_currency"] for r in maintenance if str(r["vehicle_id"]) == parts] == ["GNF"]
    assert _foreign_rows(w.t.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)
    assert _foreign_rows(other.t.tenant_id) == dict.fromkeys((*VIEWS, "availability"), 0)


# Texte EXACT de la vue de 0116 (avant la réécriture en une passe de 0122), comme référence d'équivalence.
_MAINTENANCE_0116 = """
WITH closed AS (
  SELECT wo.tenant_id, wo.work_order_id, wo.vehicle_id, dv.site_id, wo.kind,
         (wo.closed_at AT TIME ZONE dv.timezone)::date AS day,
         extract(epoch FROM wo.closed_at - wo.reported_at) AS repair_s
  FROM work_order wo
  JOIN mart_dim_vehicle dv ON dv.tenant_id = wo.tenant_id AND dv.vehicle_id = wo.vehicle_id
  WHERE wo.tenant_id = app.current_tenant_id() AND wo.closed_at IS NOT NULL
    AND wo.status NOT IN ('REJECTED', 'CANCELLED')
), labour AS (
  SELECT l.work_order_id, sum(l.minutes) AS minutes
  FROM work_order_labour l
  WHERE l.tenant_id = app.current_tenant_id()
  GROUP BY l.work_order_id
), parts AS (
  SELECT p.work_order_id, count(*) FILTER (WHERE p.total_cost IS NOT NULL) AS valued,
         count(*) FILTER (WHERE p.total_cost IS NULL) AS unvalued,
         sum(p.total_cost) AS known, array_agg(DISTINCT p.valuation_currency)
           FILTER (WHERE p.valuation_currency IS NOT NULL) AS currencies
  FROM spare_part_movement p
  WHERE p.tenant_id = app.current_tenant_id() AND p.movement_type = 'ISSUE' AND p.work_order_id IS NOT NULL
  GROUP BY p.work_order_id
), joined AS (
  SELECT c.*, COALESCE(lb.minutes, 0) AS labour_minutes, COALESCE(pt.valued, 0) AS valued,
         COALESCE(pt.unvalued, 0) AS unvalued, COALESCE(pt.known, 0) AS known, pt.currencies
  FROM closed c
  LEFT JOIN labour lb ON lb.work_order_id = c.work_order_id
  LEFT JOIN parts pt ON pt.work_order_id = c.work_order_id
), currencies AS (
  SELECT j.tenant_id, j.vehicle_id, j.day, count(DISTINCT cur) AS n, min(cur) AS currency
  FROM joined j LEFT JOIN LATERAL unnest(j.currencies) cur ON true
  GROUP BY j.tenant_id, j.vehicle_id, j.day
)
SELECT j.tenant_id, j.vehicle_id, j.site_id, j.day,
       count(*) AS work_orders_closed,
       count(*) FILTER (WHERE j.kind = 'CORRECTIVE') AS corrective_closed,
       COALESCE(sum(j.repair_s) FILTER (WHERE j.kind = 'CORRECTIVE'), 0) AS corrective_repair_seconds,
       sum(j.labour_minutes) AS labour_minutes,
       sum(j.valued) AS parts_issues_valued,
       sum(j.unvalued) AS parts_issues_unvalued,
       CASE WHEN max(cy.n) <= 1 THEN sum(j.known) END AS parts_cost_known,
       CASE WHEN max(cy.n) = 1 THEN max(cy.currency) END AS parts_currency,
       'mart-maintenance-1'::text AS rule_version
FROM joined j
JOIN currencies cy ON cy.tenant_id = j.tenant_id AND cy.vehicle_id = j.vehicle_id AND cy.day = j.day
GROUP BY j.tenant_id, j.vehicle_id, j.site_id, j.day
"""


def test_maintenance_single_pass_returns_the_rows_of_the_0116_definition(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    """0122 réécrit la vue sans auto-jointure : pour des OT à deux devises, une devise et aucune sortie, les
    lignes sont celles de la définition de 0116, colonne pour colonne."""
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    two, one, mixed = (_vehicle(client, w) for _ in range(3))
    orders = [
        _order_with_parts(client, w, api, two, "GNF"),
        _order_with_parts(client, w, api, two, "EUR"),
        _order_with_parts(client, w, api, one, "GNF"),
        _order_with_parts(client, w, api, one, "GNF"),
        _order_with_parts(client, w, api, mixed, "USD"),
        _closed_order(client, w, mixed, chief, mechanic, immobilize=True, labour_minutes=45),
    ]
    for oid in orders:
        _backdate(w, oid, 50, 50, 55)
    _backdate(w, _closed_order(client, w, mixed, chief, mechanic, immobilize=False), 80, 81, 90)

    order = " ORDER BY vehicle_id, day"
    rows = _rows(w.t.tenant_id, "SELECT * FROM mart_vehicle_maintenance_day ORDER BY vehicle_id, day")
    reference = _rows(w.t.tenant_id, "SELECT * FROM (" + _MAINTENANCE_0116 + ") ref" + order)  # noqa: S608
    assert [dict(r) for r in rows] == [dict(r) for r in reference]
    # Valeurs attendues, pour que l'égalité ne soit pas vide.
    by_vehicle: defaultdict[str, list[Any]] = defaultdict(list)
    for r in rows:
        by_vehicle[str(r["vehicle_id"])].append(r)
    assert [
        (r["work_orders_closed"], r["parts_cost_known"], r["parts_currency"]) for r in by_vehicle[two]
    ] == [
        (2, None, None)  # deux devises le même jour : coût inconnu, pas additionné
    ]
    assert [
        (r["work_orders_closed"], r["parts_cost_known"], r["parts_currency"]) for r in by_vehicle[one]
    ] == [(2, Decimal(400), "GNF")]
    assert [
        (r["work_orders_closed"], r["labour_minutes"], r["parts_issues_valued"], r["parts_currency"])
        for r in by_vehicle[mixed]
    ] == [(2, 45, 1, "USD"), (1, 0, 0, None)]


# --- Commande CLI ------------------------------------------------------------------------------------------


def test_cli_reads_a_mart_under_the_tenant_context(client: TestClient, api: Api) -> None:
    from app.cli import main

    now = datetime.now(UTC)
    tenant, vehicle, _ = _fuel_tenant(client, api, now)
    today = now.astimezone(CONAKRY).date()
    args = ["mart-read", "--tenant-id", str(tenant.tenant_id), "--mart", "fuel"]
    period = ["--from", str(today - timedelta(days=1)), "--to", str(today + timedelta(days=1))]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert main([*args, *period]) == 0
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    assert {(line["mart"], line["vehicle_id"]) for line in lines} == {("fuel", vehicle)}
    assert sum(Decimal(line["approved_liters"]) for line in lines) == Decimal("110.000")
    # Filtre par site (périmètre de l'appelant) : un autre site ne rend rien.
    with new_session() as db:
        port = read_tenant(
            db,
            tenant.tenant_id,
            "fuel",
            start=today - timedelta(days=1),
            end=today,
            site_ids=[tenant.sites["PORT"]],
        )
    assert port == []
    assert main([*args, "--from", str(today), "--to", str(today - timedelta(days=1))]) == 2
    assert main([*args, "--from", "2026-01-01", "--to", "2027-01-02"]) == 2
    assert main([*args, "--from", "2026-01-01", "--to", "2027-01-01"]) == 0  # 366 jours : admis
    for mart in ("production", "maintenance", "availability"):
        assert main(["mart-read", "--tenant-id", str(tenant.tenant_id), "--mart", mart, *period]) == 0


# --- Migration ---------------------------------------------------------------------------------------------


def test_migration_aller_retour() -> None:
    command.downgrade(_alembic_config(), "0115")
    owner = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with owner.connect() as conn:
            for view in VIEWS:
                assert conn.scalar(text("SELECT to_regclass(:v)"), {"v": f"public.{view}"}) is None
            assert (
                conn.scalar(text("SELECT to_regprocedure('app.mart_vehicle_availability_day(date, date)')"))
                is None
            )
            assert (
                conn.scalar(
                    text("SELECT to_regprocedure('app.mart_vehicle_availability_day(date, date, uuid)')")
                )
                is None
            )
    finally:
        owner.dispose()
    command.upgrade(_alembic_config(), "head")
    assert _rows(None, "SELECT count(*) AS n FROM mart_dim_site")[0]["n"] == 0
