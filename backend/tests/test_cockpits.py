"""Cockpits de direction par rôle (FINAL99 P9-23, docs/COCKPITS.md).

Réconciliation : chaque carte rendue vaut exactement ce que rend sa route source, lue par le même compte
sur la même période et le même site. Droits : un cockpit par public, une carte seulement si sa source est
lisible sur le site choisi, 404 hors portée ou d'une autre société, 403 sans aucun rôle de public.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.authz.matrix import load_matrix
from app.cockpits.service import BY_CODE, CARDS, COCKPITS, SOURCES
from app.site_objectives.service import INDICATORS
from tests.conftest import API, Account, Api
from tests.test_assignment import World, _vehicle, _vehicle_status, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _mission, _refs
from tests.test_fuel_pumps import _tank
from tests.test_maintenance import _report

Json = dict[str, Any]


def _cockpit(client: TestClient, account: Account, **params: Any) -> Json:
    query = {k: v for k, v in params.items() if v is not None}
    resp = client.get(f"{API}/cockpits", headers=account.headers, params=query)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _src(client: TestClient, account: Account, path: str, **params: Any) -> Json:
    resp = client.get(f"{API}{path}", headers=account.headers, params={k: v for k, v in params.items() if v})
    assert resp.status_code == 200, (path, resp.text)
    return resp.json()  # type: ignore[no-any-return]


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _money(items: list[tuple[Any, Any]]) -> Decimal | None:
    known = [(Decimal(a), c) for a, c in items if a is not None and c]
    return sum((a for a, _ in known), Decimal("0")) if len({c for _, c in known}) == 1 else None


def _expected(client: TestClient, who: Account, out: Json, code: str) -> Decimal | None:
    """Oracle indépendant : relit la route source et en tire le chiffre attendu."""
    site = out["site_id"]
    period = {"from": out["period_start"], "to": out["period_end"], "site_id": site}
    days = {"site_id": site}

    def vehicles(status: str | None = None) -> int:
        return int(_src(client, who, "/vehicles", site_id=site, status=status, page_size=1)["total"])

    def rel(name: str) -> Decimal | None:
        return _dec(_src(client, who, "/maintenance/reliability", **period)["totals"][name])

    def dispatch() -> list[Json]:
        q = {"period_start": out["period_start"], "period_end": out["period_end"], "site_id": site}
        return _src(client, who, "/dispatch-indicators", **q)["rows"]  # type: ignore[no-any-return]

    def fuel(name: str) -> Any:
        return _src(client, who, "/fuel/dashboard", **period)[name]

    def hse(name: str) -> Decimal:
        return Decimal(_src(client, who, "/hse/summary", days=out["period_days"], **days)[name])

    def share() -> Decimal | None:
        total = vehicles()
        return (Decimal(vehicles("AVAILABLE")) * 100 / total).quantize(Decimal("0.1")) if total else None

    def cycle() -> Decimal | None:
        rows = [r for r in dispatch() if r["avg_cycle_seconds"] is not None]
        n = sum(r["rotations_completed"] for r in rows)
        s = sum(Decimal(r["avg_cycle_seconds"]) * r["rotations_completed"] for r in rows)
        return (s / n / 60).quantize(Decimal("0.01")) if n else None

    def tonnage() -> Decimal | None:
        rows = dispatch()
        if not sum(r["measured_rotations"] for r in rows):
            return None
        return (Decimal(sum(r["measured_net_kg"] for r in rows)) / 1000).quantize(Decimal("0.001"))

    def liters(name: str) -> Decimal | None:
        value = Decimal(fuel(name))
        return None if value == 0 else value

    def margin() -> Decimal | None:
        sites = _src(client, who, "/finance/revenue", **period)["sites"]
        if not sites or any(
            s["margin"] is None or s["margin_status"] in ("PARTIAL", "INSUFFICIENT") for s in sites
        ):
            return None
        return _money([(s["margin"], s["currency"]) for s in sites])

    def quality() -> Decimal | None:
        checks = _src(client, who, "/data-quality/report", period_days=out["period_days"], **days)["checks"]
        run = [c for c in checks if c["status"] != "NO_DATA"]
        return Decimal(sum(1 for c in run if c["status"] == "TO_REVIEW")) if run else None

    oracle: dict[str, Callable[[], Decimal | None]] = {
        "FLEET_AVAILABLE_SHARE": share,
        "FLEET_IN_MAINTENANCE": lambda: Decimal(vehicles("IN_MAINTENANCE")),
        "FLEET_UNAVAILABLE": lambda: Decimal(vehicles("IMMOBILIZED") + vehicles("OUT_OF_SERVICE")),
        "TECHNICAL_AVAILABILITY": lambda: rel("availability_percent"),
        "MTBF": lambda: rel("mtbf_hours"),
        "MTTR": lambda: rel("mttr_hours"),
        "UTILIZATION": lambda: rel("utilization_percent"),
        "PRODUCTIVITY": lambda: rel("tonnes_per_operating_hour"),
        "OPEN_WORK_ORDERS": lambda: Decimal(
            _src(client, who, "/work-orders", site_id=site, open_only="true", page_size=1)["total"]
        ),
        "OPEN_MISSIONS": lambda: Decimal(
            _src(client, who, "/missions", site_id=site, open_only="true", page_size=1)["total"]
        ),
        "CYCLE_TIME": cycle,
        "MEASURED_TONNAGE": tonnage,
        "PENDING_WEIGHINGS": lambda: Decimal(sum(r["pending_rotations"] for r in dispatch())),
        "FUEL_DISTRIBUTED": lambda: liters("distributed_liters"),
        "FUEL_RECEIVED": lambda: liters("received_liters"),
        "FUEL_STOCKTAKE_VARIANCE": lambda: Decimal(fuel("stocktake_variance_liters")),
        "FUEL_OPEN_ANOMALIES": lambda: Decimal(fuel("open_anomaly_cases")),
        "FUEL_STOCK_ALERTS": lambda: Decimal(fuel("active_stock_alerts")),
        "OPERATING_COST": lambda: _money(
            [(s["total"], s["currency"]) for s in _src(client, who, "/costs/vehicles", **period)["sites"]]
        ),
        "REVENUE": lambda: _money(
            [
                (c["amount"], c["currency"])
                for c in _src(client, who, "/finance/revenue", **period)["contracts"]
            ]
        ),
        "SITE_MARGIN": margin,
        "CONTRACT_MARGIN": lambda: None,
        "HSE_INCIDENTS": lambda: hse("incidents"),
        "HSE_LOST_TIME": lambda: hse("lost_time_incidents"),
        "HSE_OPEN_INCIDENTS": lambda: hse("open_incidents"),
        "HSE_OVERDUE_ACTIONS": lambda: hse("overdue_actions"),
        "HSE_FAILED_INSPECTIONS": lambda: hse("failed_inspections"),
        "DATA_QUALITY_FINDINGS": quality,
    }
    assert set(oracle) == {c.code for c in CARDS}
    return oracle[code]()


@pytest.fixture
def seeded(client: TestClient, w: World, api: Api) -> World:  # noqa: F811
    """Jeu fictif : parc aux états variés, OT ouvert, mission ouverte, incident HSE, carburant reçu."""
    vehicles = [_vehicle(client, w) for _ in range(3)]
    _vehicle(client, w, "S2")
    assert _vehicle_status(client, w, vehicles[2], "IMMOBILIZED").status_code == 200
    assert _report(client, w, vehicles[1]).status_code == 201
    assert _mission(client, w, _assignment(client, w), _refs(client, w)).status_code == 201
    hse = api.user(w.t, "HSE")
    incident = client.post(
        f"{API}/hse/incidents",
        headers=hse.headers,
        json={
            "site_id": str(w.t.sites["S1"]),
            "category": "VEHICLE_COLLISION",
            "severity": "HIGH",
            "title": "Accrochage fictif",
            "description": "Contact fictif avec un merlon, sans blessé.",
            "occurred_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
        },
    )
    assert incident.status_code == 201, incident.text
    tank = _tank(client, w.t.admin.headers, w.t.sites["S1"])
    receipt = client.post(
        f"{API}/fuel/tanks/{tank['fuel_tank_id']}/receipts",
        headers=w.t.admin.headers,
        json={
            "liters": "640.000",
            "reference": "BL-COCKPIT-001",
            "occurred_at": (datetime.now(UTC) - timedelta(hours=2)).isoformat(),
        },
    )
    assert receipt.status_code == 201, receipt.text
    return w


# --- Catalogue ----------------------------------------------------------------------------------------


def test_permission_grants_are_exactly_the_union_of_audiences() -> None:
    grants = load_matrix().permissions["supervision.cockpit.read"].grants
    assert set(grants) == set().union(*(c.audience for c in COCKPITS))


def test_catalogue_is_consistent() -> None:
    codes = {i.code for i in INDICATORS}
    for card in CARDS:
        assert card.objective is None or card.objective in codes, card.code
        assert (card.source is None) == (card.read is None), card.code
        for permission in card.permissions():
            assert permission in load_matrix().permissions, (card.code, permission)
    for cockpit in COCKPITS:
        assert cockpit.cards and set(cockpit.cards) <= set(BY_CODE), cockpit.code
    assert {s.permission for s in SOURCES.values()} <= set(load_matrix().permissions)


# --- Réconciliation -----------------------------------------------------------------------------------


@pytest.mark.parametrize("on_site", [False, True])
def test_every_card_reconciles_with_its_source(
    client: TestClient, api: Api, seeded: World, on_site: bool
) -> None:
    direction = api.user(seeded.t, "DIRECTION")
    site = str(seeded.t.sites["S1"]) if on_site else None
    first = _cockpit(client, direction, site_id=site)
    assert [c["code"] for c in first["available"]] == [
        "DIRECTION",
        "FINANCE",
        "OPERATIONS",
        "MAINTENANCE",
        "HSE",
        "FUEL",
    ]
    seen: set[str] = set()
    for summary in first["available"]:
        out = _cockpit(client, direction, cockpit=summary["code"], site_id=site, period_days=30)
        assert out["hidden_cards"] == 0 and out["site_id"] == site
        for card in out["cards"]:
            expected = _expected(client, direction, out, card["code"])
            got = _dec(card["value"])
            assert got == expected, (summary["code"], card["code"], card)
            if card["status"] == "NO_DATA":
                assert got is None, card
            if got is None:
                assert card["status"] in ("NO_DATA", "PARTIAL", "METHOD_NOT_VALIDATED"), card
            assert card["source"] and card["definition"] and card["period"]
            seen.add(card["code"])
    # Jeu non vide : les cartes peuplées le sont vraiment.
    share = _cockpit(client, direction, cockpit="OPERATIONS", site_id=site)
    values = {c["code"]: _dec(c["value"]) for c in share["cards"]}
    assert values["OPEN_MISSIONS"] == 1 and values["OPEN_WORK_ORDERS"] == 1
    assert values["FLEET_UNAVAILABLE"] == 1
    hse = {
        c["code"]: _dec(c["value"]) for c in _cockpit(client, direction, cockpit="HSE", site_id=site)["cards"]
    }
    assert hse["HSE_INCIDENTS"] == 1
    fuel = {
        c["code"]: _dec(c["value"])
        for c in _cockpit(client, direction, cockpit="FUEL", site_id=site)["cards"]
    }
    assert fuel["FUEL_RECEIVED"] == Decimal("640")
    # Les cockpits de la direction couvrent tout le catalogue : chaque carte a été réconciliée.
    assert seen == {c.code for c in CARDS}


def test_unvalidated_contract_margin_never_shows_a_figure(
    client: TestClient, api: Api, seeded: World
) -> None:
    finance = api.user(seeded.t, "FINANCE")
    out = _cockpit(client, finance)
    assert out["cockpit"] == "FINANCE"
    card = next(c for c in out["cards"] if c["code"] == "CONTRACT_MARGIN")
    assert card["status"] == "METHOD_NOT_VALIDATED" and card["value"] is None and card["period"] == "NONE"
    assert "non validée" in card["detail"].lower()


# --- Droits par rôle et par site ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("role", "scope", "site", "offered"),
    [
        ("DIRECTION", "TENANT", None, ["DIRECTION", "FINANCE", "OPERATIONS", "MAINTENANCE", "HSE", "FUEL"]),
        ("FINANCE", "SITE", "S1", ["FINANCE"]),
        ("OPS_MANAGER", "SITE", "S1", ["OPERATIONS", "MAINTENANCE", "DISPATCH", "HSE", "FUEL"]),
        ("WORKSHOP_CHIEF", "TENANT", None, ["MAINTENANCE"]),
        ("DISPATCHER", "SITE", "S1", ["DISPATCH"]),
        ("HSE", "SITE", "S1", ["HSE"]),
        ("FUEL_MANAGER", "SITE", "S1", ["FUEL"]),
        (
            "AUDITOR",
            "TENANT",
            None,
            ["DIRECTION", "FINANCE", "OPERATIONS", "MAINTENANCE", "DISPATCH", "HSE", "FUEL"],
        ),
    ],
)
def test_each_role_sees_only_its_cockpits_and_readable_cards(
    client: TestClient,
    api: Api,
    w: World,  # noqa: F811
    role: str,
    scope: str,
    site: str | None,
    offered: list[str],
) -> None:
    account = api.user(w.t, role, scope, site)
    out = _cockpit(client, account)
    assert [c["code"] for c in out["available"]] == offered and out["cockpit"] == offered[0]
    for code in offered:
        page = _cockpit(client, account, cockpit=code)
        # Rôle seul : toutes les cartes de son cockpit relèvent de ses modules.
        if code == offered[0]:
            assert page["hidden_cards"] == 0, (role, code, page["hidden_cards"])
    for code in {c.code for c in COCKPITS} - set(offered):
        resp = client.get(f"{API}/cockpits", headers=account.headers, params={"cockpit": code})
        assert resp.status_code == 404 and resp.json()["code"] == "NOT_FOUND", (role, code)
    if scope == "SITE":
        other = client.get(
            f"{API}/cockpits", headers=account.headers, params={"site_id": str(w.t.sites["S2"])}
        )
        assert other.status_code == 404 and other.json()["code"] == "NOT_FOUND"


@pytest.mark.parametrize("role", ["TENANT_ADMIN", "HR", "MECHANIC", "STOREKEEPER"])
def test_roles_without_audience_are_refused(client: TestClient, api: Api, w: World, role: str) -> None:  # noqa: F811
    resp = client.get(f"{API}/cockpits", headers=api.user(w.t, role).headers)
    assert resp.status_code == 403 and resp.json()["code"] == "PERMISSION_DENIED"


def test_card_needs_its_module_on_the_chosen_site(client: TestClient, api: Api, seeded: World) -> None:
    """Chef d'atelier sur S1 et HSE sur toute la société : sur S2, les cartes atelier disparaissent."""
    reader = api.user(seeded.t, "WORKSHOP_CHIEF", "SITE", "S1")
    body = {"user_account_id": str(reader.user_id), "role_code": "HSE", "scope_type": "TENANT"}
    assert (
        client.post(f"{API}/role-assignments", headers=seeded.t.admin.headers, json=body).status_code == 201
    )
    s1 = _cockpit(client, reader, cockpit="MAINTENANCE", site_id=str(seeded.t.sites["S1"]))
    s2 = _cockpit(client, reader, cockpit="MAINTENANCE", site_id=str(seeded.t.sites["S2"]))
    assert s1["hidden_cards"] == 0
    # Restent les comptages que le HSE lit sur toute la société (parc, OT) ; ni fiabilité ni coût sur S2.
    assert {c["code"] for c in s2["cards"]} == {
        "FLEET_IN_MAINTENANCE",
        "FLEET_UNAVAILABLE",
        "OPEN_WORK_ORDERS",
    }
    assert s2["hidden_cards"] == len(BY_COCKPIT_CARDS["MAINTENANCE"]) - 3
    # Les cartes restantes portent bien sur S2 seul : aucune donnée de S1.
    unavailable = next(c for c in s2["cards"] if c["code"] == "FLEET_UNAVAILABLE")
    assert _dec(unavailable["value"]) == 0


BY_COCKPIT_CARDS = {c.code: c.cards for c in COCKPITS}


def test_other_tenant_sees_nothing_of_ours(client: TestClient, api: Api, seeded: World) -> None:
    other = api.tenant()
    foreign = api.user(other, "DIRECTION")
    resp = client.get(
        f"{API}/cockpits", headers=foreign.headers, params={"site_id": str(seeded.t.sites["S1"])}
    )
    assert resp.status_code == 404 and resp.json()["code"] == "NOT_FOUND"
    out = _cockpit(client, foreign, cockpit="OPERATIONS")
    values = {c["code"]: c for c in out["cards"]}
    assert values["FLEET_AVAILABLE_SHARE"]["status"] == "NO_DATA"
    assert _dec(values["OPEN_MISSIONS"]["value"]) == 0 and _dec(values["OPEN_WORK_ORDERS"]["value"]) == 0
    hse = {c["code"]: c for c in _cockpit(client, foreign, cockpit="HSE")["cards"]}
    assert _dec(hse["HSE_INCIDENTS"]["value"]) == 0


def test_unknown_parameters_are_rejected(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    direction = api.user(w.t, "DIRECTION")
    for params in ({"period_days": 15}, {"cockpit": "UNKNOWN"}, {"tenant_id": str(w.t.tenant_id)}):
        assert client.get(f"{API}/cockpits", headers=direction.headers, params=params).status_code == 422


# --- Objectifs ----------------------------------------------------------------------------------------


def test_objectives_only_with_a_site_and_only_on_cards_that_have_one(
    client: TestClient, api: Api, seeded: World
) -> None:
    ops = api.user(seeded.t, "OPS_MANAGER")
    url = f"{API}/sites/{seeded.t.sites['S1']}/objectives"
    body = {
        "indicator": "TECHNICAL_AVAILABILITY",
        "unit": "%",
        "direction": "INCREASE",
        "target_value": "90",
        "reason": "Objectif fictif de test",
        "expected_version": 0,
    }
    assert client.post(url, headers=ops.headers, json=body).status_code == 201
    tenant_wide = _cockpit(client, ops, cockpit="MAINTENANCE")
    assert tenant_wide["objectives"] == "SITE_REQUIRED"
    assert all(c["objective"] is None for c in tenant_wide["cards"])
    on_site = _cockpit(client, ops, cockpit="MAINTENANCE", site_id=str(seeded.t.sites["S1"]))
    assert on_site["objectives"] == "AVAILABLE"
    cards = {c["code"]: c for c in on_site["cards"]}
    # Saisi maintenant : la période de 30 jours n'est pas couverte, pas d'écart (docs/OBJECTIFS_SITES.md).
    assert cards["TECHNICAL_AVAILABILITY"]["objective"]["indicator"] == "TECHNICAL_AVAILABILITY"
    assert cards["TECHNICAL_AVAILABILITY"]["objective"]["status"] in ("NOT_DEFINED", "CHANGED_DURING_PERIOD")
    assert cards["MTBF"]["objective"]["status"] == "NOT_DEFINED"
    assert cards["OPEN_WORK_ORDERS"]["objective"] is None
    # Même réponse que la route des objectifs, sur la même période.
    evaluation = client.get(
        f"{url}/evaluation",
        headers=ops.headers,
        params={"from": on_site["period_start"], "to": on_site["period_end"]},
    ).json()
    direct = {i["indicator"]: i for i in evaluation["indicators"]}
    assert cards["TECHNICAL_AVAILABILITY"]["objective"] == direct["TECHNICAL_AVAILABILITY"]
