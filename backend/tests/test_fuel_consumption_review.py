"""Examen des consommations : mêmes résultats que la fiche de l'engin, explications, portée, non évalués."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from fastapi.testclient import TestClient

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.fuel.models import FuelIssue, FuelIssueDecision
from app.workforce.models import Driver
from tests.conftest import API, Api, TenantFixture
from tests.test_control_tower import _ok, _vehicle

URL = f"{API}/fuel/consumption-review"
NOW = datetime.now(UTC).replace(microsecond=0)
# (jours avant maintenant, litres, compteur horaire ou None, plein complet)
Fill = tuple[float, int, int | None, bool]
USUAL: list[Fill] = [(60 - 8 * i, 1000, 100 * i, True) for i in range(5)]  # 10 L/h, dernier plein à J-28


def _tank(client: TestClient, t: TenantFixture, site: str) -> uuid.UUID:
    body = {
        "site_id": str(t.sites[site]),
        "code": f"C-{site}",
        "fuel_type": "DIESEL",
        "capacity_liters": 90000,
    }
    created = client.post(f"{API}/fuel/tanks", headers=t.admin.headers, json=body)
    return uuid.UUID(_ok(created)["fuel_tank_id"])


def _driver(t: TenantFixture, site: str) -> uuid.UUID:
    driver = Driver(
        tenant_id=t.tenant_id,
        site_id=t.sites[site],
        employee_number=f"F-{uuid.uuid4().hex[:8]}",
        last_name="Fictif",
        first_name="Conducteur",
        created_by=t.admin.user_id,
        updated_by=t.admin.user_id,
    )
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.add(driver)
        db.flush()
        driver_id = driver.driver_id
        db.commit()
    return driver_id


def _fill(
    t: TenantFixture,
    site: str,
    tank: uuid.UUID,
    driver: uuid.UUID,
    vehicle: str,
    fills: list[Fill],
    decision: str = "APPROVED",
) -> None:
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for days, liters, meter, full in fills:
            issue = FuelIssue(
                tenant_id=t.tenant_id,
                site_id=t.sites[site],
                fuel_tank_id=tank,
                vehicle_id=uuid.UUID(vehicle),
                driver_id=driver,
                liters=liters,
                meter_kind=None if meter is None else "HOUR_METER",
                meter_value=meter,
                full_tank=full,
                requested_at=NOW - timedelta(days=days),
                requested_by=t.admin.user_id,
            )
            db.add(issue)
            db.flush()
            db.add(
                FuelIssueDecision(
                    tenant_id=t.tenant_id,
                    fuel_issue_id=issue.fuel_issue_id,
                    decision=decision,
                    reason_code=None if decision == "APPROVED" else "OTHER",
                    decided_by=t.admin.user_id,
                )
            )
        db.commit()


def _review(client: TestClient, headers: dict[str, str], **params: object) -> dict:  # type: ignore[type-arg]
    return _ok(client.get(URL, headers=headers, params=params), 200)


def test_review_explains_gaps_and_says_what_it_could_not_assess(client: TestClient, api: Api) -> None:
    t = api.tenant()
    manager = api.user(t, "FUEL_MANAGER", "SITE", "S1")
    tank, driver = _tank(client, t, "S1"), _driver(t, "S1")
    high, short, normal, recent, unmetered = (_vehicle(client, t, "S1") for _ in range(5))
    # 20 L/h au lieu de 10, dont un ravitaillement sans compteur, puis encore 30 L/h.
    _fill(
        t,
        "S1",
        tank,
        driver,
        high,
        [*USUAL, (21, 500, None, False), (20, 1500, 500, True), (10, 3000, 600, True)],
    )
    _fill(t, "S1", tank, driver, short, [*USUAL, (20, 400, 420, True)])  # 20 L/h sur 20 h au lieu de 100
    _fill(t, "S1", tank, driver, normal, [*USUAL, (20, 1500, 500, True)])  # 15 L/h : au seuil, pas au-delà
    _fill(t, "S1", tank, driver, recent, [(20, 900, 0, True), (10, 9000, 100, True)])  # sans historique
    _fill(t, "S1", tank, driver, unmetered, [(20, 900, None, False)])
    # Une demande refusée n'est pas une sortie.
    _fill(t, "S1", tank, driver, normal, [(5, 9000, 510, True)], decision="REJECTED")

    page = _review(client, manager.headers)
    shown = [
        (i["vehicle_id"], D(i["rate_liters_per_unit"]), D(i["comparison_median_rate"]), D(i["excess_liters"]))
        for i in page["items"]
    ]
    assert shown == [  # les plus gros volumes d'abord
        (high, D(30), D(10), D(2000)),
        (high, D(20), D(10), D(1000)),
        (short, D(20), D(10), D(200)),
    ]
    assert [(i["checks"], i["fill_count"], i["unmetered_fill_count"]) for i in page["items"]] == [
        (["REPEATED"], 1, 0),
        (["UNMETERED_FILL"], 2, 1),
        (["SHORT_INTERVAL"], 1, 0),
    ]
    assert [D(i["excess_percent"]) for i in page["items"]] == [D(200), D(100), D(100)]
    assert (
        page["vehicles_assessed"],
        page["vehicles_insufficient_history"],
        page["vehicles_without_interval"],
    ) == (3, 1, 1)
    # Aucun nom ni identifiant de conducteur : l'écart concerne un engin, pas une personne.
    assert not any("driver" in key for item in page["items"] for key in item)

    # Même référence et même verdict que la fiche de l'engin.
    for vehicle in (high, short, normal, recent):
        sheet = _ok(client.get(f"{API}/fuel/vehicles/{vehicle}/consumption", headers=manager.headers), 200)[
            "items"
        ]
        flagged = {i["fuel_issue_id"]: i for i in page["items"] if i["vehicle_id"] == vehicle}
        assert {i["fuel_issue_id"] for i in sheet if i["is_anomaly"]} == set(flagged)
        for row in sheet:
            assert all(flagged[row["fuel_issue_id"]][k] == v for k, v in row.items() if row["is_anomaly"])

    second = _review(client, manager.headers, page=2, page_size=2)
    assert second["total"] == 3 and [i["vehicle_id"] for i in second["items"]] == [short]
    # Période plus courte : seul le dernier écart, avec la même référence calculée sur l'historique complet.
    week = _review(client, manager.headers, days=12)
    assert [D(i["excess_liters"]) for i in week["items"]] == [D(2000)]
    for days in (6, 91, "x"):
        assert client.get(URL, headers=manager.headers, params={"days": days}).status_code == 422


def test_bounded_history_gives_the_same_reference_as_the_vehicle_sheet(client: TestClient, api: Api) -> None:
    """35 pleins avant la période, plus que l'historique relu : la référence reste celle de la fiche."""
    t = api.tenant()
    vehicle = _vehicle(client, t, "S1")
    old: list[Fill] = [(90 - 2 * i, 800 + 37 * (i % 7), 100 * i, True) for i in range(35)]  # jusqu'à J-22
    new: list[Fill] = [
        (6, 2500, 3500, True),
        (4, 900, 3600, True),
        (3, 2600, 3700, True),
        (2, 5000, 3800, True),
    ]
    _fill(t, "S1", _tank(client, t, "S1"), _driver(t, "S1"), vehicle, old + new)
    headers = api.user(t, "OPS_MANAGER").headers
    sheet = _ok(
        client.get(f"{API}/fuel/vehicles/{vehicle}/consumption", headers=headers, params={"page_size": 100}),
        200,
    )["items"]
    expected = {i["fuel_issue_id"]: i["comparison_median_rate"] for i in sheet if i["is_anomaly"]}
    page = _review(client, headers, days=7)
    assert (
        len(expected) == 3
        and {i["fuel_issue_id"]: i["comparison_median_rate"] for i in page["items"]} == expected
    )
    assert sorted(i["consecutive_count"] for i in page["items"]) == [1, 1, 2]


def test_review_stays_within_site_and_tenant(client: TestClient, api: Api) -> None:
    t, other = api.tenant(), api.tenant()
    for site in ("S1", "S2"):
        vehicle = _vehicle(client, t, site)
        _fill(
            t,
            site,
            _tank(client, t, site),
            _driver(t, site),
            vehicle,
            [*USUAL, (20, 2500, 500, True)],
        )
    s1 = api.user(t, "FUEL_MANAGER", "SITE", "S1")
    ops, stranger = api.user(t, "OPS_MANAGER"), api.user(other, "OPS_MANAGER")
    mine = _review(client, s1.headers)
    assert {i["site_id"] for i in mine["items"]} == {str(t.sites["S1"])}
    assert (mine["total"], mine["vehicles_assessed"]) == (1, 1)
    assert _review(client, ops.headers)["total"] == 2
    assert _review(client, ops.headers, site_id=str(t.sites["S2"]))["total"] == 1
    empty = _review(client, stranger.headers)
    assert (empty["total"], empty["vehicles_assessed"], empty["vehicles_without_interval"]) == (0, 0, 0)
    for who, site in ((s1, t.sites["S2"]), (stranger, t.sites["S1"])):
        assert client.get(URL, headers=who.headers, params={"site_id": str(site)}).status_code == 404
    assert client.get(URL, headers=api.user(t, "MECHANIC").headers).status_code == 403
