"""Rapprochement des faits analytiques avec leurs sources (FINAL99 P14-04) sur PostgreSQL réel.

Complète test_data_marts.py, test_analytics_api.py et test_mart_rotation.py, sans les répéter : annulation
simple d'une pesée, mission annulée, renvoi à l'identique, deux fuseaux dans une société, minuit local du
carburant et des clôtures d'OT, coût de pièces inconnu, jour de changement d'heure, égalité écran / CSV
cellule par cellule.
"""

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Api
from tests.test_analytics_api import _all
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_cycle_statistics import _route
from tests.test_data_marts import CONAKRY, _fuel_tenant, _local_bounds, _order_with_parts
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_maintenance import _act, _report
from tests.test_maintenance_reliability import _backdate_at
from tests.test_weighing import _ticket, _weighbridge


def _sql(tenant: uuid.UUID, statement: str, **params: object) -> None:
    with new_session() as db:
        set_tenant_context(db, tenant)
        db.execute(text(statement), params)
        db.commit()


def _timezone(tenant: uuid.UUID, site: uuid.UUID, name: str) -> None:
    _sql(tenant, "UPDATE site SET timezone = :z WHERE site_id = :s", z=name, s=site)


def _read(client: TestClient, fact: str, headers: dict[str, str], **params: object) -> list[dict[str, Any]]:
    """Lignes de l'API, après contrôle que le CSV porte les mêmes valeurs, cellule par cellule."""
    items = _all(client, fact, headers, **params)
    resp = client.get(f"{API}/analytics/{fact}/export", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    lines = list(csv.DictReader(io.StringIO(resp.content.decode("utf-8-sig")), delimiter=";"))
    assert len(lines) == len(items)
    for line, item in zip(lines, items, strict=True):
        for name, cell in line.items():
            value = item[name]
            if name == "unloaded_at":
                assert datetime.fromisoformat(cell) == datetime.fromisoformat(value)
            else:  # inconnu (null) : cellule vide, jamais « 0 »
                assert cell == ("" if value is None else str(value)), (fact, name)
    return items


# --- Production --------------------------------------------------------------------------------------------


def test_voided_ticket_resend_and_cancelled_mission(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    bridge = _weighbridge(client, w)
    mid = _mission(client, w, _assignment(client, w), _refs(client, w)).json()["mission_id"]
    cycle = ("ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "UNLOADED")
    for event in ("DEPARTED", *cycle, *cycle, "ARRIVED_LOADING"):
        assert _event(client, w, mid, event).status_code == 200, event
    # Mission annulée pendant la 3e rotation : les deux rotations terminées restent, la 3e est abandonnée.
    for event in ("SUSPENDED", "CANCELLED"):
        resp = _event(client, w, mid, event, reason_code="PLAN_CHANGED")
        assert resp.status_code == 200, resp.text
    rotations = client.get(f"{API}/missions/{mid}", headers=w.ops.headers).json()["rotations"]
    assert [r["status"] for r in rotations] == ["COMPLETED", "COMPLETED", "ABORTED"]
    r1, r2 = (r["rotation_id"] for r in rotations[:2])

    today = datetime.now(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    start, end = _local_bounds(first, last, CONAKRY)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    names = ("rotations_completed", "measured_rotations", "measured_net_kg", "pending_rotations")

    def state() -> tuple[int, ...]:
        rows = _read(client, "production", w.ops.headers, **period)
        assert len(_read(client, "rotations", w.ops.headers, **period)) == 2
        (screen,) = client.get(
            f"{API}/dispatch-indicators",
            headers=w.ops.headers,
            params={"period_start": start.isoformat(), "period_end": end.isoformat()},
        ).json()["rows"]
        got = tuple(sum(r[name] for r in rows) for name in names)
        assert got == tuple(screen[name] for name in names)
        return (*got, sum(r["unweighed_rotations"] for r in rows))

    def weigh(rotation: str, expected: int = 201, **extra: object) -> dict[str, object]:
        body = _ticket(rotation, bridge, **extra)  # type: ignore[arg-type]
        resp = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=body)
        assert resp.status_code == expected, resp.text
        return {**body, "id": resp.json()["weighing_ticket_id"]}

    def void(ticket: dict[str, object]) -> None:
        url = f"{API}/weighing-tickets/{ticket['id']}/void"
        resp = client.post(url, headers=w.ops.headers, json={"reason_code": "WRONG_VEHICLE"})
        assert resp.status_code == 200, resp.text

    assert state() == (2, 0, 0, 0, 2)
    ticket = weigh(r1)
    assert state() == (2, 1, 34_000, 0, 1)
    again = {k: v for k, v in ticket.items() if k != "id"}
    resent = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=again)
    assert resent.status_code == 200 and state() == (2, 1, 34_000, 0, 1)  # renvoi : aucun double compte
    void(ticket)
    assert state() == (2, 0, 0, 0, 2)  # annulée sans correctif : rotation « sans pesée », pas « 0 t pesée »
    weigh(r1, tare_kg=22_000)
    assert state() == (2, 1, 30_000, 0, 1)
    # Saisie dégradée approuvée PUIS annulée : deux décisions, aucun tonnage.
    degraded = weigh(r2, source="MANUAL_DEGRADED", degraded_reason="WEIGHBRIDGE_DOWN")
    assert state() == (2, 1, 30_000, 1, 0)
    approver = api.user(w.t, "OPS_MANAGER")
    url = f"{API}/weighing-tickets/{degraded['id']}/approve"
    assert client.post(url, headers=approver.headers, json={}).status_code == 200
    assert state() == (2, 2, 64_000, 0, 0)
    void(degraded)
    assert state() == (2, 1, 30_000, 0, 1)


def test_each_site_keeps_its_own_local_day(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    """Même instant (23 h 30 UTC), deux sites de fuseaux différents : deux jours, et les sites se somment."""
    for site in ("S1", "S2"):
        _route(client, w, [30], site=site)
    _timezone(w.t.tenant_id, w.t.sites["S1"], "Africa/Lagos")  # UTC+1 ; S2 reste à l'heure de la société
    _sql(
        w.t.tenant_id,
        "UPDATE rotation SET loading_started_at = '2026-03-10T22:00:00Z', loaded_at = '2026-03-10T22:30:00Z',"
        " unloading_started_at = '2026-03-10T23:00:00Z', unloaded_at = '2026-03-10T23:30:00Z'",
    )
    period = {"from": "2026-03-10", "to": "2026-03-11"}
    for fact in ("production", "rotations"):
        rows = _read(client, fact, w.ops.headers, **period)
        assert {(r["site_code"], r["day"]) for r in rows} == {("S1", "2026-03-11"), ("S2", "2026-03-10")}
        by_site = [
            _read(client, fact, w.ops.headers, **period, site_id=str(w.t.sites[s])) for s in ("S1", "S2")
        ]
        assert [len(part) for part in by_site] == [1, 1]
        assert sorted([*by_site[0], *by_site[1]], key=str) == sorted(rows, key=str)
        s2 = api.user(w.t, "OPS_MANAGER", "SITE", "S2")
        assert _read(client, fact, s2.headers, **period) == by_site[1]


# --- Carburant ---------------------------------------------------------------------------------------------


def test_fuel_day_edges_and_exact_liters(client: TestClient, api: Api) -> None:
    tenant, _, _ = _fuel_tenant(client, api, datetime.now(UTC))
    _timezone(tenant.tenant_id, tenant.sites["MINE"], "Africa/Lagos")
    midnight = datetime(2026, 3, 10, 23, tzinfo=UTC)  # 11 mars 00:00 à Lagos
    for at, liters in (
        (midnight - timedelta(microseconds=1), "0.001"),
        (midnight, "99999.999"),
        (midnight + timedelta(hours=1), "0.002"),
        (midnight + timedelta(days=1), "7.000"),
    ):
        _sql(
            tenant.tenant_id,
            "INSERT INTO fuel_issue (tenant_id, site_id, fuel_tank_id, vehicle_id, driver_id, liters,"
            " requested_at, requested_by) SELECT tenant_id, site_id, fuel_tank_id, vehicle_id, driver_id,"
            " CAST(:l AS numeric), :at, requested_by FROM fuel_issue LIMIT 1",
            l=liters,
            at=at,
        )
    period = {"from": "2026-03-10", "to": "2026-03-11"}
    rows = _read(client, "fuel", tenant.admin.headers, **period)
    # Aucune décision : en attente, jamais dans les litres approuvés ; somme décimale exacte au millilitre.
    assert [
        (r["day"], r["issues_requested"], r["pending_liters"], Decimal(r["approved_liters"])) for r in rows
    ] == [("2026-03-10", 1, "0.001", 0), ("2026-03-11", 2, "100000.001", 0)]


# --- Maintenance -------------------------------------------------------------------------------------------


def _order_with_unvalued_part(client: TestClient, w: World, api: Api, vehicle: str) -> str:  # noqa: F811
    """OT clôturé dont la seule sortie de pièces vient d'un stock reçu sans prix."""
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    keeper = api.user(w.t, "STOREKEEPER", "SITE", "S1").headers
    oid = str(_report(client, w, vehicle).json()["work_order_id"])
    suffix = uuid.uuid4().hex[:6].upper()

    def post(path: str, **body: object) -> dict[str, Any]:
        resp = client.post(f"{API}/{path}", headers=keeper, json=body or None)
        assert resp.status_code in (200, 201), (path, resp.text)
        return dict(resp.json())

    part = post("parts", code=f"P-{suffix}", name="Filtre", unit="EACH")
    store = post("part-stores", site_id=str(w.t.sites["S1"]), code=f"M-{suffix}", name="Atelier")
    stock = {
        "spare_part_store_id": store["spare_part_store_id"],
        "spare_part_id": part["spare_part_id"],
    }
    post("part-movements/receipts", **stock, quantity="3.000", reference=f"R-{suffix}")
    held = post("part-reservations", **stock, work_order_id=oid, quantity="2.000", reference=f"S-{suffix}")
    post(f"part-reservations/{held['spare_part_reservation_id']}/consume")
    for kind, who, body in (
        ("decision", chief, {"action": "APPROVE"}),
        ("decision", chief, {"action": "ASSIGN", "assigned_to": str(mechanic.user_id)}),
        ("progress", mechanic, {"action": "START"}),
        ("progress", mechanic, {"action": "SUBMIT", "work_done": "Remplacement fictif"}),
        ("decision", chief, {"action": "QC_PASS"}),
    ):
        resp = _act(client, kind, oid, who.headers, **body)
        assert resp.status_code == 200, (body, resp.text)
    return oid


def test_unknown_parts_cost_is_null_and_closing_day_is_local(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    _timezone(w.t.tenant_id, w.t.sites["S1"], "Africa/Lagos")
    unknown, partial = _vehicle(client, w), _vehicle(client, w)
    midnight = datetime(2026, 3, 10, 23, tzinfo=UTC)  # 11 mars 00:00 à Lagos
    reported = midnight - timedelta(hours=5)

    def close(oid: str, at: datetime) -> None:
        _backdate_at(w, oid, reported=reported, closed=at)

    close(_order_with_unvalued_part(client, w, api, unknown), midnight - timedelta(seconds=1))
    close(_order_with_unvalued_part(client, w, api, partial), midnight)
    close(_order_with_parts(client, w, api, partial), midnight + timedelta(hours=1))
    # OT annulé, bloquant : ni clôture, ni immobilisation, ni panne.
    dropped = _report(client, w, unknown, immobilize=True).json()["work_order_id"]
    resp = _act(client, "decision", dropped, chief.headers, action="CANCEL", reason_code="DUPLICATE")
    assert resp.status_code == 200, resp.text

    period = {"from": "2026-03-10", "to": "2026-03-11"}
    rows = {r["vehicle_id"]: r for r in _read(client, "maintenance", chief.headers, **period)}
    assert set(rows) == {unknown, partial}
    a, b = rows[unknown], rows[partial]
    assert (a["day"], a["work_orders_closed"], a["corrective_repair_seconds"]) == (
        "2026-03-10",
        1,
        "17999.000000",
    )
    assert (b["day"], b["work_orders_closed"]) == ("2026-03-11", 2)
    # Une partie valorisée : montant connu, incomplétude signalée par le compteur.
    assert (b["parts_issues_valued"], b["parts_issues_unvalued"]) == (1, 1)
    assert Decimal(b["parts_cost_known"]) == 200 and b["parts_currency"] == "GNF"
    # Aucune sortie valorisée : coût INCONNU, jamais « 0 ».
    assert (a["parts_issues_valued"], a["parts_issues_unvalued"]) == (0, 1)
    assert a["parts_cost_known"] is None and a["parts_currency"] is None

    today = datetime.now(ZoneInfo("Africa/Lagos")).date()
    now = {"from": (today - timedelta(days=1)).isoformat(), "to": today.isoformat(), "vehicle_id": unknown}
    days = _all(client, "availability", chief.headers, **now)  # jour en cours : pas de CSV comparable
    assert days and all((Decimal(r["downtime_seconds"]), r["failures"]) == (0, 0) for r in days)


# --- Disponibilité -----------------------------------------------------------------------------------------


def test_availability_on_clock_change_and_future_days(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    chief = api.user(w.t, "WORKSHOP_CHIEF").headers
    vehicle = _vehicle(client, w)
    _timezone(w.t.tenant_id, w.t.sites["S1"], "Europe/Paris")

    def seconds(first: date, last: date, read: Any = _read) -> dict[str, Decimal]:
        rows = read(client, "availability", chief, **{"from": str(first), "to": str(last)})
        assert {r["vehicle_id"] for r in rows} == {vehicle}
        return {r["day"]: Decimal(r["service_seconds"]) for r in rows}

    # Passage à l'heure d'été (23 h) puis à l'heure d'hiver (25 h) : durée réelle du jour local.
    assert seconds(date(2026, 3, 28), date(2026, 3, 30)) == {
        "2026-03-28": 86_400,
        "2026-03-29": 82_800,
        "2026-03-30": 86_400,
    }
    assert seconds(date(2026, 10, 25), date(2026, 10, 25)) == {"2026-10-25": 90_000}
    # Jour en cours partiel ; jours à venir absents (inconnus), pas à zéro.
    today = datetime.now(ZoneInfo("Europe/Paris")).date()
    # Lecture seule : la durée du jour en cours avance entre la lecture et l'export.
    current = seconds(today, today + timedelta(days=3), _all)
    assert date.fromisoformat(max(current)) <= datetime.now(ZoneInfo("Europe/Paris")).date()
    assert 0 <= current[str(today)] <= 90_000
