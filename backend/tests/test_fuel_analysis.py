"""P9-13 : analyses carburant déterministes servies par GET /fuel/dashboard?analysis=true.

Données fictives construites ici. Vérifie les écarts statistiques par engin et par site, la prévision
évaluée sur le passé, la suggestion de réapprovisionnement, l'isolation société et la portée par site.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D
from typing import Any

from fastapi.testclient import TestClient

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.fuel.models import FuelIssue, FuelIssueDecision, FuelStockMovement
from tests.conftest import API, Api, TenantFixture
from tests.test_control_tower import _ok, _vehicle
from tests.test_fuel_consumption_review import _driver, _fill, _tank

URL = f"{API}/fuel/dashboard"
NOW = datetime.now(UTC).replace(microsecond=0)


def _analysis(client: TestClient, headers: dict[str, str], **params: object) -> dict[str, Any]:
    query = {
        "from": (NOW - timedelta(days=10)).isoformat(),
        "to": NOW.isoformat(),
        "analysis": "true",
        **params,
    }
    data = _ok(client.get(URL, headers=headers, params=query), 200)
    assert data["analysis"] is not None
    return data["analysis"]  # type: ignore[no-any-return]


def _daily_issues(
    t: TenantFixture, site: str, tank: uuid.UUID, vehicle: str, *, days: int, liters: int, stock: int
) -> None:
    """Réception initiale puis une sortie approuvée par jour, écrites avec leur mouvement de stock."""
    driver = _driver(t, site)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.add(
            FuelStockMovement(
                tenant_id=t.tenant_id,
                site_id=t.sites[site],
                fuel_tank_id=tank,
                movement_type="RECEIPT",
                liters=stock,
                reference=f"BL-{uuid.uuid4().hex[:8]}",
                occurred_at=NOW - timedelta(days=days + 1),
                recorded_by=t.admin.user_id,
            )
        )
        for offset in range(1, days + 1):
            issue = FuelIssue(
                tenant_id=t.tenant_id,
                site_id=t.sites[site],
                fuel_tank_id=tank,
                vehicle_id=uuid.UUID(vehicle),
                driver_id=driver,
                liters=liters,
                requested_at=NOW - timedelta(days=offset),
                requested_by=t.admin.user_id,
            )
            db.add(issue)
            db.flush()
            db.add(
                FuelIssueDecision(
                    tenant_id=t.tenant_id,
                    fuel_issue_id=issue.fuel_issue_id,
                    decision="APPROVED",
                    decided_by=t.admin.user_id,
                )
            )
            db.add(
                FuelStockMovement(
                    tenant_id=t.tenant_id,
                    site_id=t.sites[site],
                    fuel_tank_id=tank,
                    movement_type="ISSUE",
                    liters=liters,
                    fuel_issue_id=issue.fuel_issue_id,
                    occurred_at=issue.requested_at,
                    recorded_by=t.admin.user_id,
                )
            )
        db.commit()


def test_analysis_is_opt_in_and_parameters_are_bounded(client: TestClient, api: Api) -> None:
    t = api.tenant()
    plain = _ok(client.get(URL, headers=t.admin.headers), 200)
    assert plain["analysis"] is None
    for lead in (0, 61, "x"):
        response = client.get(
            URL, headers=t.admin.headers, params={"analysis": "true", "lead_time_days": lead}
        )
        assert response.status_code == 422, response.text
    empty = _analysis(client, t.admin.headers)
    assert (empty["vehicles"], empty["vehicles_total"], empty["sites"], empty["tanks"]) == ([], 0, [], [])
    assert empty["method_version"] == "fuel-analysis-v1"
    assert empty["parameters"]["lead_time_days"] == 3


def test_vehicle_deviation_uses_median_and_mad_and_refuses_thin_history(client: TestClient, api: Api) -> None:
    t = api.tenant()
    tank, driver = _tank(client, t, "S1"), _driver(t, "S1")
    regular, recent = _vehicle(client, t, "S1"), _vehicle(client, t, "S1")
    # 7 périodes de 100 h autour de 10 L/h, puis une période à 25 L/h dans la fenêtre analysée.
    liters = [1000, 1020, 980, 1010, 990, 1000, 1005]
    history = [(85 - 10 * i, 1000 if i == 0 else liters[i - 1], 100 * i, True) for i in range(8)]
    _fill(t, "S1", tank, driver, regular, [*history, (5, 2500, 800, True)])
    # Trois périodes seulement : pas de conclusion.
    _fill(t, "S1", tank, driver, recent, [(40, 900, 0, True), (30, 1000, 100, True), (20, 1000, 200, True)])
    _fill(t, "S1", tank, driver, recent, [(15, 1000, 300, True), (4, 3000, 400, True)])

    analysis = _analysis(client, api.user(t, "FUEL_MANAGER", "SITE", "S1").headers)
    rows = {row["vehicle_id"]: row for row in analysis["vehicles"]}
    flagged = rows[regular]
    assert (flagged["deviation_count"], flagged["intervals_in_period"], flagged["meter_kind"]) == (
        1,
        1,
        "HOUR_METER",
    )
    check = flagged["latest"]
    assert (check["status"], check["sample_size"], D(check["value"]), D(check["median"])) == (
        "DEVIATION_HIGH",
        7,
        D(25),
        D(10),
    )
    assert D(check["score"]) > D("3.5")
    thin = rows[recent]["latest"]
    assert (thin["status"], thin["sample_size"], thin["minimum_sample_size"], thin["score"]) == (
        "INSUFFICIENT_DATA",
        3,
        6,
        None,
    )
    assert analysis["vehicles"][0]["vehicle_id"] == regular  # les écarts d'abord
    (site,) = analysis["sites"]
    assert (
        site["vehicles_with_fills"],
        site["vehicles_with_deviation"],
        site["vehicles_insufficient_history"],
    ) == (
        2,
        1,
        1,
    )
    # L'écart concerne un engin : aucun conducteur dans la réponse.
    assert "driver" not in str(analysis)


def test_tank_forecast_is_backtested_and_replenishment_is_only_a_suggestion(
    client: TestClient, api: Api
) -> None:
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    old_tank, young_tank = _tank(client, t, "S1"), _tank(client, t, "S2")
    _daily_issues(t, "S1", old_tank, vehicle, days=59, liters=100, stock=10000)
    _daily_issues(t, "S2", young_tank, _vehicle(client, t, "S2"), days=10, liters=50, stock=5000)
    headers = t.admin.headers

    analysis = _analysis(client, headers)
    tanks = {row["fuel_tank_id"]: row for row in analysis["tanks"]}
    old = tanks[str(old_tank)]
    assert (old["status"], D(old["available_liters"]), D(old["daily_mean_liters"])) == (
        "AVAILABLE",
        D(4100),
        D(100),
    )
    assert len(old["folds"]) == 4 and all(
        D(f["predicted_liters"]) == D(f["actual_liters"]) for f in old["folds"]
    )
    assert (D(old["error_share"]), old["high_error"], D(old["days_of_cover"])) == (D(0), False, D(41))
    assert D(old["projected_stock_liters"]) == D(3400)
    calm = old["replenishment"]
    # Pas de seuil bas sur la cuve : stock de sécurité nul ; point de commande = 100 L × 3 j.
    assert (calm["status"], D(calm["reorder_point_liters"]), D(calm["days_until_reorder_point"])) == (
        "NOT_NEEDED",
        D(300),
        D(38),
    )
    assert D(calm["incoming_liters"]) == 0

    young = tanks[str(young_tank)]
    assert (young["status"], young["history_days"], young["minimum_history_days"]) == (
        "INSUFFICIENT_DATA",
        11,
        42,
    )
    assert young["daily_mean_liters"] is None and young["replenishment"]["status"] == "NOT_COMPUTED"

    urgent = _analysis(client, headers, lead_time_days=45)
    old_urgent = next(row for row in urgent["tanks"] if row["fuel_tank_id"] == str(old_tank))["replenishment"]
    # 4100 L ≤ 4500 L : à la livraison il resterait 4100 − 4500 < 0, donc la capacité entière (90 000 L).
    assert (old_urgent["status"], D(old_urgent["suggested_liters"])) == ("REORDER_SUGGESTED", D(90000))
    # Suggestion seulement : aucune commande n'a été créée.
    assert _ok(client.get(f"{API}/fuel/purchases", headers=headers), 200)["total"] == 0

    s1 = next(row for row in analysis["sites"] if row["site_id"] == str(t.sites["S1"]))
    weekly = s1["weekly"]
    assert (weekly["status"], weekly["sample_size"], D(weekly["value"]), D(weekly["median"])) == (
        "WITHIN_RANGE",
        7,
        D(700),
        D(700),
    )
    s2 = next(row for row in analysis["sites"] if row["site_id"] == str(t.sites["S2"]))
    assert (s2["weekly"]["status"], s2["weekly"]["sample_size"]) == ("INSUFFICIENT_DATA", 0)


def test_analysis_stays_within_tenant_and_sites(client: TestClient, api: Api) -> None:
    t, other = api.tenant(), api.tenant()
    for site in ("S1", "S2"):
        _daily_issues(
            t, site, _tank(client, t, site), _vehicle(client, t, site), days=45, liters=80, stock=8000
        )
    _daily_issues(
        other, "S1", _tank(client, other, "S1"), _vehicle(client, other, "S1"), days=45, liters=80, stock=8000
    )
    s1 = api.user(t, "FUEL_MANAGER", "SITE", "S1")
    mine = _analysis(client, s1.headers)
    for key in ("vehicles", "sites", "tanks"):
        assert {row["site_id"] for row in mine[key]} == {str(t.sites["S1"])}, key
    everything = _analysis(client, api.user(t, "OPS_MANAGER").headers)
    assert len(everything["tanks"]) == 2 and everything["vehicles_total"] == 2
    only_s2 = _analysis(client, t.admin.headers, site_id=str(t.sites["S2"]))
    assert {row["site_id"] for row in only_s2["tanks"]} == {str(t.sites["S2"])}
    assert {row["site_id"] for row in only_s2["vehicles"]} == {str(t.sites["S2"])}

    stranger = api.user(other, "OPS_MANAGER")
    theirs = _analysis(client, stranger.headers)
    assert {row["site_id"] for row in theirs["tanks"]} == {str(other.sites["S1"])}
    mine_ids = {str(site) for site in t.sites.values()}
    assert not mine_ids & {row["site_id"] for key in ("vehicles", "sites", "tanks") for row in theirs[key]}
    # Site d'une autre société ou hors portée : 404 ; rôle sans lecture carburant : 403.
    params = {"analysis": "true"}
    for who, site in ((s1, t.sites["S2"]), (stranger, t.sites["S1"])):
        response = client.get(URL, headers=who.headers, params={**params, "site_id": str(site)})
        assert response.status_code == 404, response.text
    assert client.get(URL, headers=api.user(t, "MECHANIC").headers, params=params).status_code == 403
