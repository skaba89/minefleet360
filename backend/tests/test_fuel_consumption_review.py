"""Examen des consommations : mêmes résultats que la fiche de l'engin, explications, portée, non évalués."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.core.db import new_session
from app.core.idempotency import IdempotencyRecord, request_fingerprint
from app.core.tenancy import set_tenant_context
from app.fuel.models import FuelIssue, FuelIssueDecision
from app.workforce.models import Driver
from tests.conftest import API, Account, Api, TenantFixture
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


def _flagged(client: TestClient, t: TenantFixture, site: str = "S1") -> tuple[str, uuid.UUID, uuid.UUID]:
    vehicle, tank, driver = _vehicle(client, t, site), _tank(client, t, site), _driver(t, site)
    _fill(t, site, tank, driver, vehicle, [*USUAL, (20, 2500, 500, True), (10, 1000, 600, True)])
    return vehicle, tank, driver


def test_followup_hides_the_gap_until_the_figures_change(client: TestClient, api: Api) -> None:
    t = api.tenant()
    vehicle, tank, driver = _flagged(client, t)
    manager, ops = api.user(t, "FUEL_MANAGER", "SITE", "S1"), api.user(t, "OPS_MANAGER")
    finance = api.user(t, "FINANCE")
    (gap,) = _review(client, manager.headers)["items"]
    assert gap["review"] is None
    url = f"{API}/fuel/issues/{gap['fuel_issue_id']}/consumption-reviews"
    body = {
        "meter_kind": "HOUR_METER",
        "outcome": "EXPLAINED",
        "comment": "Piste en réfection, vérifié sur place",
    }
    for bad in ({"outcome": "FRAUD"}, {"comment": "court"}, {"comment": " " * 20}, {"meter_kind": "X"}):
        assert client.post(url, headers=manager.headers, json={**body, **bad}).status_code == 422
    assert client.post(url, headers=finance.headers, json=body).status_code == 403

    first = _ok(client.post(url, headers=manager.headers, json=body))
    assert (D(first["rate"]), D(first["comparison_rate"]), D(first["excess_liters"])) == (
        D(25),
        D(10),
        D(1500),
    )
    assert client.post(url, headers=ops.headers, json=body).status_code == 409  # vérification non vue
    hidden = _review(client, manager.headers)
    assert (hidden["items"], hidden["total"], hidden["reviewed_count"]) == ([], 0, 1)
    # Le lecteur des stocks voit le classement et sa date, pas le commentaire ni son auteur.
    (shown,) = _review(client, finance.headers, include_reviewed=True)["items"]
    assert shown["review"]["outcome"] == "EXPLAINED" and shown["review"]["outdated"] is False
    assert set(shown["review"]) == {"fuel_consumption_review_id", "outcome", "reviewed_at", "outdated"}
    assert client.get(url, headers=finance.headers).status_code == 403

    change = {
        **body,
        "outcome": "MECHANICAL_CHECK",
        "comment": "Contrôle des injecteurs demandé",
        "current_review_id": first["fuel_consumption_review_id"],
    }
    _ok(client.post(url, headers=ops.headers, json=change))
    history = _ok(client.get(url, headers=api.user(t, "AUDITOR").headers), 200)
    assert [h["outcome"] for h in history["items"]] == ["MECHANICAL_CHECK", "EXPLAINED"]
    assert [h["actor_user_id"] for h in history["items"]] == [str(ops.user_id), str(manager.user_id)]

    # Un ravitaillement approuvé plus tard change le calcul : l'écart revient, son historique reste.
    _fill(t, "S1", tank, driver, vehicle, [(22, 500, None, False)])
    (back,) = _review(client, manager.headers)["items"]
    assert D(back["rate_liters_per_unit"]) == D(30) and back["review"]["outdated"] is True
    assert _ok(client.get(url, headers=ops.headers), 200)["total"] == 2


def test_followup_refuses_normal_periods_other_sites_and_races(client: TestClient, api: Api) -> None:
    t, other = api.tenant(), api.tenant()
    vehicle, _, _ = _flagged(client, t)
    ops, elsewhere = api.user(t, "OPS_MANAGER"), api.user(t, "FUEL_MANAGER", "SITE", "S2")
    stranger = api.user(other, "OPS_MANAGER")
    sheet = _ok(client.get(f"{API}/fuel/vehicles/{vehicle}/consumption", headers=ops.headers), 200)["items"]
    normal = next(i["fuel_issue_id"] for i in sheet if not i["is_anomaly"])
    gap = next(i["fuel_issue_id"] for i in sheet if i["is_anomaly"])
    body = {"meter_kind": "HOUR_METER", "outcome": "MONITOR", "comment": "À surveiller au prochain plein"}

    def post(issue: str, who: Account, **extra: str) -> int:
        url = f"{API}/fuel/issues/{issue}/consumption-reviews"
        return client.post(url, headers=who.headers, json={**body, **extra}).status_code

    assert post(normal, ops) == 409
    assert post(gap, ops, meter_kind="ODOMETER") == 409
    assert post(gap, elsewhere) == post(gap, stranger) == post(str(uuid.uuid4()), ops) == 404
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: post(gap, ops), range(2))) == [201, 409]
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE fuel_consumption_review SET outcome = 'EXPLAINED'"))


def test_workshop_request_follows_the_mechanical_check(client: TestClient, api: Api) -> None:
    t = api.tenant()
    vehicle, tank, driver = _flagged(client, t)
    ops, manager = api.user(t, "OPS_MANAGER"), api.user(t, "FUEL_MANAGER", "SITE", "S1")
    chief, elsewhere = api.user(t, "WORKSHOP_CHIEF"), api.user(t, "OPS_MANAGER", "SITE", "S2")
    (gap,) = _review(client, ops.headers)["items"]
    assert gap["work_order"] is None
    ref = {"fuel_issue_id": gap["fuel_issue_id"], "meter_kind": "HOUR_METER"}
    url = f"{API}/fuel/issues/{gap['fuel_issue_id']}/consumption-reviews"

    def ask(who: Account, gap_ref: dict[str, str] = ref, engine: str = vehicle) -> httpx.Response:
        body = {"vehicle_id": engine, "symptom_code": "OTHER", "description": "Fictif", "fuel_gap": gap_ref}
        return client.post(f"{API}/work-orders", headers=who.headers, json=body)

    def classify(outcome: str, seen: str | None) -> str:
        body = {"meter_kind": "HOUR_METER", "outcome": outcome, "comment": "Vérification fictive"}
        done = client.post(url, headers=manager.headers, json={**body, "current_review_id": seen})
        return str(_ok(done)["fuel_consumption_review_id"])

    assert ask(ops).status_code == 409  # personne n'a encore demandé de contrôle mécanique
    seen = classify("MONITOR", None)
    assert ask(ops).status_code == 409
    seen = classify("MECHANICAL_CHECK", seen)
    # L'écart reste visible tant que l'atelier n'a rien reçu.
    waiting = _review(client, ops.headers)
    assert (waiting["total"], waiting["reviewed_count"]) == (1, 0)
    assert ask(manager).status_code == 403  # aucun droit nouveau pour le carburant
    assert ask(chief).status_code == 422  # l'atelier ne lit pas les stocks : écart « introuvable »
    assert ask(elsewhere).status_code == 422
    assert ask(ops, engine=_vehicle(client, t, "S1")).status_code == 422  # autre engin
    assert ask(ops, {**ref, "meter_kind": "ODOMETER"}).status_code == 409

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: ask(ops), range(2)))
    assert sorted(a.status_code for a in answers) == [201, 409]
    order = next(a for a in answers if a.status_code == 201)
    order_id = order.json()["work_order_id"]
    assert _review(client, ops.headers)["total"] == 0
    (done,) = _review(client, ops.headers, include_reviewed=True)["items"]
    assert (done["work_order"]["work_order_id"], done["work_order"]["status"]) == (order_id, "REQUESTED")
    # Le carburant sait que l'atelier est saisi, sans lire l'ordre de travail.
    (partial,) = _review(client, manager.headers, include_reviewed=True)["items"]
    assert partial["work_order"]["linked_at"] is not None
    assert [partial["work_order"][key] for key in ("work_order_id", "number", "status")] == [None] * 3

    # Demande écartée par l'atelier : l'écart revient et peut être transmis de nouveau.
    reject = {"action": "REJECT", "reason_code": "NOT_A_FAULT"}
    headers = {**chief.headers, "If-Match": order.headers["ETag"]}
    rejected = client.post(f"{API}/work-orders/{order_id}/decision", headers=headers, json=reject)
    assert rejected.status_code == 200, rejected.text
    assert _review(client, ops.headers)["total"] == 1
    second = _ok(ask(ops))["work_order_id"]
    assert second != order_id
    # Un calcul modifié redemande une vérification avant toute nouvelle demande.
    _fill(t, "S1", tank, driver, vehicle, [(22, 500, None, False)])
    assert ask(ops).status_code == 409
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE fuel_consumption_work_order SET meter_kind = 'ODOMETER'"))


def test_offline_breakdown_keeps_its_key_after_the_new_field(client: TestClient, api: Api) -> None:
    """Un signalement mis en attente avant l'ajout de `fuel_gap` est rejoué sans doublon ni refus."""
    t = api.tenant()
    vehicle, ops = _vehicle(client, t, "S1"), api.user(t, "OPS_MANAGER")
    body = {"vehicle_id": vehicle, "symptom_code": "ENGINE"}
    headers = {**ops.headers, "Idempotency-Key": str(uuid.uuid4())}
    first = _ok(client.post(f"{API}/work-orders", headers=headers, json=body))
    again = _ok(client.post(f"{API}/work-orders", headers=headers, json={**body, "fuel_gap": None}))
    assert again["work_order_id"] == first["work_order_id"]
    # Empreinte identique à celle d'un corps antérieur à ce champ.
    old = {
        "vehicle_id": vehicle,
        "symptom_code": "ENGINE",
        "priority": "NORMAL",
        "description": None,
        "immobilize": False,
        "mission_id": None,
        "reported_at": None,
    }
    payload = json.dumps(old, sort_keys=True, separators=(",", ":")).encode()
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        kept = db.scalar(
            select(IdempotencyRecord.request_hash).where(
                IdempotencyRecord.idempotency_key == headers["Idempotency-Key"]
            )
        )
        assert kept == request_fingerprint("POST", "/work-orders", payload)


def test_review_also_flags_consumption_that_is_too_low(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    tank, driver = _tank(client, t, "S1"), _driver(t, "S1")
    low, edge, mixed = (_vehicle(client, t, "S1") for _ in range(3))
    # 4 L/h sur 250 h au lieu de 10 L/h sur 100 h, puis encore 5 L/h.
    _fill(
        t,
        "S1",
        tank,
        driver,
        low,
        [*USUAL, (21, 100, None, False), (20, 900, 650, True), (10, 500, 750, True)],
    )
    # 6,667 L/h : juste au-dessus de 10 / 1,5, donc dans la référence.
    _fill(t, "S1", tank, driver, edge, [*USUAL, (20, 2000, 700, True)])
    _fill(t, "S1", tank, driver, mixed, [*USUAL, (20, 3000, 500, True), (10, 300, 600, True)])

    page = _review(client, ops.headers)
    shown = [
        (i["vehicle_id"], i["direction"], D(i["excess_liters"]), D(i["excess_percent"]), i["checks"])
        for i in page["items"]
    ]
    assert shown == [  # les plus gros volumes d'abord, dans les deux sens
        (mixed, "HIGH", D(2000), D(200), []),
        (low, "LOW", D(-1500), D(-60), ["LONG_INTERVAL"]),
        (mixed, "LOW", D(-700), D(-70), []),  # sens opposé à la période précédente : pas une répétition
        (low, "LOW", D(-500), D(-50), ["REPEATED"]),
    ]
    assert [i["vehicle_id"] for i in _review(client, ops.headers, direction="LOW")["items"]] == [
        low,
        mixed,
        low,
    ]
    assert _review(client, ops.headers, direction="HIGH")["total"] == 1
    assert client.get(URL, headers=ops.headers, params={"direction": "FRAUD"}).status_code == 422
    sheet = _ok(client.get(f"{API}/fuel/vehicles/{edge}/consumption", headers=ops.headers), 200)["items"]
    assert {i["direction"] for i in sheet} == {None} and not any(i["is_anomaly"] for i in sheet)

    # Même suivi que pour un excès : classement, puis contrôle demandé à l'atelier.
    gap = page["items"][1]
    body = {"meter_kind": "HOUR_METER", "outcome": "MECHANICAL_CHECK", "comment": "Compteur à contrôler"}
    url = f"{API}/fuel/issues/{gap['fuel_issue_id']}/consumption-reviews"
    assert D(_ok(client.post(url, headers=ops.headers, json=body))["excess_liters"]) == D(-1500)
    order = {
        "vehicle_id": low,
        "symptom_code": "ELECTRICAL",
        "fuel_gap": {"fuel_issue_id": gap["fuel_issue_id"], "meter_kind": "HOUR_METER"},
    }
    _ok(client.post(f"{API}/work-orders", headers=ops.headers, json=order))
    assert _review(client, ops.headers)["reviewed_count"] == 1
