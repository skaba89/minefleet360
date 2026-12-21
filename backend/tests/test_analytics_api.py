"""API analytique des data marts (FINAL99 P11-11) sur PostgreSQL réel.

Réconciliation à trois termes : réponse de l'API = lignes de la vue (lues sous le contexte de la société) =
écran source (`/dispatch-indicators`, `/fuel/dashboard`, `/maintenance/reliability`). Sécurité : permission
absente → 403 ; site, engin ou matière hors périmètre ou d'une autre société → 404 ; aucune ligne d'une autre
société ni d'un site non couvert ; bornes de période → 422 ; pagination ; export CSV journalisé sans personne
ni identifiant technique ; fraîcheur et provenance.
"""

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.authz.matrix import load_matrix
from app.marts import service
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_data_marts import CONAKRY, _completed_rotations, _fuel_tenant, _local_bounds, _rows, _world
from tests.test_dispatch import _refs
from tests.test_maintenance_reliability import _backdate, _closed_order
from tests.test_weighing import _ticket, _weighbridge

ROUTES = {
    "production": "dispatch.indicators.read",
    "fuel": "fuel.stock.read",
    "maintenance": "maintenance.reliability.read",
    "availability": "maintenance.reliability.read",
    "rotations": "dispatch.indicators.read",
}
EXPORTS = {
    "production": "analytics.production.export",
    "fuel": "analytics.fuel.export",
    "maintenance": "analytics.maintenance.export",
    "availability": "analytics.maintenance.export",
    "rotations": "analytics.rotations.export",
}


def _get(client: TestClient, fact: str, headers: dict[str, str], **params: object) -> Any:
    return client.get(f"{API}/analytics/{fact}", headers=headers, params=params)


def _all(client: TestClient, fact: str, headers: dict[str, str], **params: object) -> list[dict[str, Any]]:
    resp = _get(client, fact, headers, page_size=200, **params)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == len(body["items"]), "jeu de test plus grand qu'une page"
    return list(body["items"])


def _same(api_rows: list[dict[str, Any]], view_rows: list[Any]) -> None:
    """Chaque ligne de l'API est la ligne de la vue, champ pour champ (hors libellés de dimension)."""
    assert len(api_rows) == len(view_rows)
    by_key = {
        (str(r["day"]), str(r["site_id"]), str(r.get("vehicle_id") or r.get("material_id"))): r
        for r in view_rows
    }
    for row in api_rows:
        key = (str(row["day"]), str(row["site_id"]), str(row.get("vehicle_id") or row.get("material_id")))
        view = by_key[key]
        for name, value in row.items():
            if name in ("site_code", "fleet_number", "material_code"):
                continue
            expected = view[name]
            if isinstance(expected, Decimal):
                assert Decimal(value) == expected, (name, row)
            else:
                assert value == (str(expected) if isinstance(expected, uuid.UUID | date) else expected), name


# --- Permissions -------------------------------------------------------------------------------------------


def test_permissions_are_those_of_the_source_screens() -> None:
    matrix = load_matrix()
    routes = matrix.route_permissions()
    for fact, permission in ROUTES.items():
        assert routes[("GET", f"/analytics/{fact}")] == permission == service.FACTS[fact].read_permission
        export = EXPORTS[fact]
        assert routes[("GET", f"/analytics/{fact}/export")] == export == service.FACTS[fact].export_permission
        # Rôles et portées de l'export = ceux de l'écran source, exactement.
        assert matrix.permissions[export].grants == matrix.permissions[permission].grants, export
        assert matrix.permissions[export].audit_action == service.AUDIT_ACTION
        assert matrix.permissions[export].kind == "export" and matrix.permissions[export].site_bound


# --- Production --------------------------------------------------------------------------------------------


def test_production_api_equals_view_equals_dispatch_indicators(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    refs = _refs(client, w)
    bridge = _weighbridge(client, w)
    _, (r1, _r2) = _completed_rotations(client, w, refs, 2)
    ticket = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(r1, bridge))
    assert ticket.status_code == 201, ticket.text
    other = _world(client, api)
    _completed_rotations(client, other, _refs(client, other), 1)

    today = datetime.now(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    start, end = _local_bounds(first, last, CONAKRY)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    resp = _get(client, "production", w.ops.headers, page_size=200, **period)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    view = _rows(
        w.t.tenant_id, "SELECT * FROM mart_site_production_day WHERE day BETWEEN :a AND :b", a=first, b=last
    )
    _same(body["items"], view)
    assert {r["site_code"] for r in body["items"]} == {"S1"}
    assert all(r["material_code"] for r in body["items"])
    screen = client.get(
        f"{API}/dispatch-indicators",
        headers=w.ops.headers,
        params={"period_start": start.isoformat(), "period_end": end.isoformat()},
    ).json()["rows"]
    sums: dict[tuple[str, str], dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for r in body["items"]:
        s = sums[(r["site_id"], r["material_id"])]
        for key in ("rotations_completed", "measured_net_kg", "measured_rotations", "pending_rotations"):
            s[key] += r[key]
    assert {k: dict(v) for k, v in sums.items()} == {
        (r["site_id"], r["material_id"]): {
            "rotations_completed": r["rotations_completed"],
            "measured_net_kg": r["measured_net_kg"],
            "measured_rotations": r["measured_rotations"],
            "pending_rotations": r["pending_rotations"],
        }
        for r in screen
    }
    assert sum(r["rotations_completed"] for r in body["items"]) == 2
    assert sum(r["measured_rotations"] for r in body["items"]) == 1
    # Fraîcheur et provenance.
    assert body["provenance"] == {
        "source": "mart_site_production_day",
        "source_kind": "VIEW",
        "migration": "0116",
        "rule_version": "mart-production-1",
        "source_tables": ["rotation", "mission", "weighing_ticket", "weighing_ticket_decision"],
        "reconciles_with": "GET /dispatch-indicators",
        "grain": "site × jour local × matière",
        "day_basis": "jour local du déchargement (rotation terminée), site de la mission",
    }
    assert {r["rule_version"] for r in body["items"]} == {body["provenance"]["rule_version"]}
    fresh = body["freshness"]
    assert fresh["materialized"] is False and fresh["last_source_at"] is not None
    assert datetime.fromisoformat(fresh["last_source_at"]) <= datetime.fromisoformat(fresh["computed_at"])
    assert body["limits"]

    # Autre société : aucune ligne de A ; site et matière de A → 404 (comme absents).
    foreign = _all(client, "production", other.ops.headers, **period)
    assert len(foreign) == 1 and {r["site_id"] for r in foreign} == {str(other.t.sites["S1"])}
    material = body["items"][0]["material_id"]
    for params in (
        {"site_id": str(w.t.sites["S1"])},
        {"material_id": material},
        {"site_id": str(uuid.uuid4())},
    ):
        denied = _get(client, "production", other.ops.headers, **period, **params)
        assert denied.status_code == 404 and denied.json()["code"] == "NOT_FOUND", params
    # Filtre matière et site dans le périmètre.
    assert _all(client, "production", w.ops.headers, **period, material_id=material) == [
        r for r in body["items"] if r["material_id"] == material
    ]
    assert _all(client, "production", w.ops.headers, **period, site_id=str(w.t.sites["S2"])) == []
    # Dispatcher limité au site S1 : S2 hors périmètre → 404 ; sans filtre, ses lignes seulement.
    assert (
        _get(client, "production", w.dispatcher.headers, **period, site_id=str(w.t.sites["S2"])).status_code
        == 404
    )
    assert _all(client, "production", w.dispatcher.headers, **period) == body["items"]
    # Rôle sans la permission de l'écran source.
    for headers in (w.hr.headers, w.t.admin.headers):
        for path in ("/analytics/production", "/analytics/production/export"):
            denied = client.get(f"{API}{path}", headers=headers, params=period)
            assert denied.status_code == 403 and denied.json()["code"] == "PERMISSION_DENIED", path


# --- Carburant ---------------------------------------------------------------------------------------------


def test_fuel_api_scope_bounds_and_csv(client: TestClient, api: Api) -> None:
    now = datetime.now(UTC)
    tenant, vehicle, _ = _fuel_tenant(client, api, now)
    other, other_vehicle, _ = _fuel_tenant(client, api, now)
    today = now.astimezone(CONAKRY).date()
    first, last = today - timedelta(days=1), today + timedelta(days=1)
    start, end = _local_bounds(first, last, CONAKRY)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    admin = tenant.admin.headers

    items = _all(client, "fuel", admin, **period)
    view = _rows(
        tenant.tenant_id, "SELECT * FROM mart_vehicle_fuel_day WHERE day BETWEEN :a AND :b", a=first, b=last
    )
    _same(items, view)
    dashboard = client.get(
        f"{API}/fuel/dashboard", headers=admin, params={"from": start.isoformat(), "to": end.isoformat()}
    ).json()
    approved = sum((Decimal(r["approved_liters"]) for r in items), Decimal(0))
    assert approved == Decimal(dashboard["distributed_liters"]) == Decimal("110.000")
    assert {r["vehicle_id"] for r in items} == {vehicle} and {r["fleet_number"] for r in items} == {
        "POMPE-VEH-01"
    }
    assert _all(client, "fuel", admin, **period, vehicle_id=vehicle) == items

    # Droits par site : rôle limité au PORT → rien ; MINE ou l'engin (au MINE) → 404.
    port = api.user(tenant, "OPS_MANAGER", "SITE", "PORT")
    assert _all(client, "fuel", port.headers, **period) == []
    for params in ({"site_id": str(tenant.sites["MINE"])}, {"vehicle_id": vehicle}):
        resp = _get(client, "fuel", port.headers, **period, **params)
        assert resp.status_code == 404, params
        resp = client.get(f"{API}/analytics/fuel/export", headers=port.headers, params={**period, **params})
        assert resp.status_code == 404, params
    mine = api.user(tenant, "FUEL_MANAGER", "SITE", "MINE")
    assert _all(client, "fuel", mine.headers, **period) == items
    # Autre société : aucune ligne de A, références de A → 404.
    assert {r["vehicle_id"] for r in _all(client, "fuel", other.admin.headers, **period)} == {other_vehicle}
    for params in ({"site_id": str(tenant.sites["MINE"])}, {"vehicle_id": vehicle}):
        assert _get(client, "fuel", other.admin.headers, **period, **params).status_code == 404, params
    # Rôle sans permission.
    hr = api.user(tenant, "HR")
    assert _get(client, "fuel", hr.headers, **period).status_code == 403
    assert client.get(f"{API}/analytics/fuel/export", headers=hr.headers, params=period).status_code == 403

    # Bornes : dates inversées, plus de 366 jours, paramètre inconnu → 422 ; 366 jours admis.
    bad: tuple[dict[str, object], ...] = (
        {"from": "2026-03-02", "to": "2026-03-01"},
        {"from": "2026-01-01", "to": "2027-01-02"},
        {"from": "2026-01-01"},
        {**period, "tenant_id": str(other.tenant_id)},
        {**period, "page_size": 201},
    )
    for query in bad:
        resp = client.get(f"{API}/analytics/fuel", headers=admin, params=query)
        assert resp.status_code == 422 and resp.json()["code"] == "VALIDATION_ERROR", query
    assert _get(client, "fuel", admin, **{"from": "2026-01-01", "to": "2026-12-31"}).status_code == 200

    # Export CSV : mêmes lignes, codes au lieu des identifiants, journalisé.
    resp = client.get(f"{API}/analytics/fuel/export", headers=admin, params=period)
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.headers["X-Export-Rows"] == str(len(items)) and resp.headers["X-Export-Truncated"] == "false"
    assert (
        resp.headers["X-Rule-Version"] == "mart-fuel-1"
        and resp.headers["X-Source"] == "mart_vehicle_fuel_day"
    )
    assert resp.headers["X-Last-Source-At"] and resp.headers["X-Computed-At"]
    text = resp.content.decode("utf-8")
    lines = text.lstrip("﻿").splitlines()
    assert lines[0].split(";")[:4] == ['"day"', '"site_code"', '"fleet_number"', '"issues_requested"']
    assert len(lines) == 1 + len(items)
    assert '"MINE"' in lines[1] and '"POMPE-VEH-01"' in lines[1]
    assert vehicle not in text and str(tenant.sites["MINE"]) not in text and "@" not in text
    approved_col = lines[0].split(";").index('"approved_liters"')
    assert sum(Decimal(line.split(";")[approved_col].strip('"')) for line in lines[1:]) == Decimal("110.000")
    events = client.get(f"{API}/audit-events", headers=admin, params={"action": service.AUDIT_ACTION}).json()[
        "items"
    ]
    assert len(events) == 1 and events[0]["outcome"] == "SUCCESS"
    assert events[0]["after_data"]["fact"] == "fuel" and events[0]["after_data"]["rows"] == len(items)


def test_csv_export_without_site_is_filtered_row_by_row_for_a_site_account(
    client: TestClient, api: Api
) -> None:
    """P13-13 : export SANS `site_id` par un compte limité à un site → seules les lignes de ses sites."""
    now = datetime.now(UTC)
    tenant, vehicle, _ = _fuel_tenant(client, api, now)
    today = now.astimezone(CONAKRY).date()
    period = {"from": (today - timedelta(days=1)).isoformat(), "to": (today + timedelta(days=1)).isoformat()}

    def export(headers: dict[str, str]) -> tuple[str, list[str]]:
        resp = client.get(f"{API}/analytics/fuel/export", headers=headers, params=period)
        assert resp.status_code == 200, resp.text
        lines = resp.text.lstrip("\ufeff").strip().splitlines()
        assert resp.headers["X-Export-Rows"] == str(len(lines) - 1)
        return resp.text, lines[1:]

    _, every = export(tenant.admin.headers)
    assert every and all(line.split(";")[1] == '"MINE"' for line in every)
    text, port_rows = export(api.user(tenant, "OPS_MANAGER", "SITE", "PORT").headers)
    assert port_rows == [] and "POMPE-VEH-01" not in text and '"MINE"' not in text
    _, mine_rows = export(api.user(tenant, "FUEL_MANAGER", "SITE", "MINE").headers)
    assert mine_rows == every
    assert vehicle not in text


def test_export_is_bounded_and_flags_truncation(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    tenant, _, _ = _fuel_tenant(client, api, now)
    monkeypatch.setattr(service, "MAX_EXPORT_ROWS", 1)
    today = now.astimezone(CONAKRY).date()
    params = {"from": (today - timedelta(days=30)).isoformat(), "to": today.isoformat()}
    ops = api.user(tenant, "OPS_MANAGER")  # disponibilité : un engin × 31 jours
    resp = client.get(f"{API}/analytics/availability/export", headers=ops.headers, params=params)
    assert resp.status_code == 200, resp.text
    assert resp.headers["X-Export-Rows"] == "1" and resp.headers["X-Export-Truncated"] == "true"
    assert len(resp.content.decode("utf-8").splitlines()) == 2


# --- Maintenance et disponibilité --------------------------------------------------------------------------


def test_maintenance_and_availability_api_reconcile_and_paginate(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    worn, spare, idle = (_vehicle(client, w) for _ in range(3))
    for vehicle, blocking, minutes, times in (
        (worn, True, 30, (10, 12, 20)),
        (worn, False, 0, (30, 40, 45)),
        (spare, True, 60, (50, 50, 60)),
    ):
        _backdate(
            w,
            _closed_order(client, w, vehicle, chief, mechanic, immobilize=blocking, labour_minutes=minutes),
            *times,
        )
    other = _world(client, api)
    foreign_vehicle = _vehicle(client, other)

    first, last = date(2026, 1, 1), date(2026, 1, 5)
    start, end = _local_bounds(first, last, CONAKRY)
    period = {"from": first.isoformat(), "to": last.isoformat()}
    availability = _all(client, "availability", chief.headers, **period)
    assert len(availability) == 3 * 5  # 3 engins × 5 jours, jours sans événement compris
    _same(
        availability,
        _rows(w.t.tenant_id, "SELECT * FROM app.mart_vehicle_availability_day(:a, :b)", a=first, b=last),
    )
    maintenance = _all(client, "maintenance", chief.headers, **period)
    _same(
        maintenance,
        _rows(
            w.t.tenant_id,
            "SELECT * FROM mart_vehicle_maintenance_day WHERE day BETWEEN :a AND :b",
            a=first,
            b=last,
        ),
    )
    reliability = client.get(
        f"{API}/maintenance/reliability",
        headers=chief.headers,
        params={"from": start.isoformat(), "to": end.isoformat()},
    ).json()["vehicles"]

    def hours(seconds: Decimal) -> str:
        return str((seconds / 3600).quantize(Decimal("0.01")))

    for row in reliability:
        days = [r for r in availability if r["vehicle_id"] == row["vehicle_id"]]
        assert hours(sum((Decimal(r["service_seconds"]) for r in days), Decimal(0))) == row["service_hours"]
        assert hours(sum((Decimal(r["downtime_seconds"]) for r in days), Decimal(0))) == row["downtime_hours"]
        assert sum(r["failures"] for r in days) == row["failures"]
        closed = [r for r in maintenance if r["vehicle_id"] == row["vehicle_id"]]
        assert sum(r["corrective_closed"] for r in closed) == row["closed_corrective"]
        labour = Decimal(sum(r["labour_minutes"] for r in closed))
        assert str((labour / 60).quantize(Decimal("0.01"))) == row["labour_hours"]
    assert {r["vehicle_id"] for r in reliability} == {worn, spare, idle}
    assert next(r for r in reliability if r["vehicle_id"] == worn)["downtime_hours"] == "15.00"

    # Pagination : pages successives = lecture complète, sans doublon ; page au-delà : vide, total exact.
    pages = []
    for number in (1, 2, 3):
        resp = _get(client, "availability", chief.headers, **period, page=number, page_size=7)
        assert resp.status_code == 200 and resp.json()["total"] == 15
        pages += resp.json()["items"]
    assert pages == availability
    beyond = _get(client, "availability", chief.headers, **period, page=9, page_size=7).json()
    assert beyond["items"] == [] and beyond["total"] == 15
    assert _all(client, "availability", chief.headers, **period, vehicle_id=worn) == [
        r for r in availability if r["vehicle_id"] == worn
    ]

    # Droits par site et autre société.
    s2_chief = api.user(w.t, "WORKSHOP_CHIEF", "SITE", "S2")
    assert _all(client, "availability", s2_chief.headers, **period) == []
    assert _all(client, "maintenance", s2_chief.headers, **period) == []
    for fact in ("maintenance", "availability"):
        assert _get(client, fact, s2_chief.headers, **period, vehicle_id=worn).status_code == 404
        assert _get(client, fact, s2_chief.headers, **period, site_id=str(w.t.sites["S1"])).status_code == 404
    other_chief = api.user(other.t, "WORKSHOP_CHIEF")
    foreign = _all(client, "availability", other_chief.headers, **period)
    assert {r["vehicle_id"] for r in foreign} == {foreign_vehicle}
    assert _get(client, "availability", other_chief.headers, **period, vehicle_id=worn).status_code == 404
    assert _get(client, "maintenance", w.hr.headers, **period).status_code == 403

    # Export maintenance : sans identifiant, journalisé, même nombre de lignes.
    resp = client.get(f"{API}/analytics/maintenance/export", headers=chief.headers, params=period)
    assert resp.status_code == 200, resp.text
    text = resp.content.decode("utf-8")
    assert len(text.splitlines()) == 1 + len(maintenance)
    assert worn not in text and str(chief.user_id) not in text and str(mechanic.user_id) not in text
