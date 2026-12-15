"""Coûts unitaires (km, heure, tonne, mission) : dénominateurs, bornes et droits (docs/COUTS_UNITAIRES.md).

Jeux de données fixes et fictifs : taux de main-d'œuvre 50 000 GNF/h ; 120 min ⇒ 100 000,00 GNF ; pesée
pont-bascule 52 000 − 18 000 kg = 34 t par rotation.
"""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.costs.service import _ratio
from tests.conftest import API, Api
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_costs import _work_order_with_labour
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_fuel_pumps import _assigned_vehicle_and_driver
from tests.test_weighing import _ticket, _weighbridge

RATE = {"hourly_rate": "50000.00", "currency": "GNF", "valid_from": "2026-01-01"}


def _rated(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    finance = api.user(w.t, "FINANCE")
    created = client.post(f"{API}/costs/labour-rates", headers=finance.headers, json=RATE)
    assert created.status_code == 201, created.text


def _hauled(client: TestClient, w: World) -> tuple[str, list[str]]:  # noqa: F811
    """Une mission terminée de trois rotations (S1) ; renvoie l'engin et les rotations."""
    assignment = _assignment(client, w)
    mid = _mission(client, w, assignment, _refs(client, w)).json()["mission_id"]
    assert _event(client, w, mid, "DEPARTED").status_code == 200
    for _ in range(3):
        for event in ("ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "UNLOADED"):
            assert _event(client, w, mid, event).status_code == 200, event
    assert _event(client, w, mid, "COMPLETED").status_code == 200
    rotations = client.get(f"{API}/missions/{mid}", headers=w.ops.headers).json()["rotations"]
    assert len(rotations) == 3
    return str(assignment["vehicle_id"]), [r["rotation_id"] for r in rotations]


def _row(client: TestClient, headers: dict[str, str], vehicle: str) -> dict:  # type: ignore[type-arg]
    resp = client.get(f"{API}/costs/vehicles", headers=headers)
    assert resp.status_code == 200, resp.text
    return next(v for v in resp.json()["vehicles"] if v["vehicle_id"] == vehicle)


def test_tonnage_and_cost_per_tonne_follow_dispatch_indicator_rights(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    """Le chef d'atelier lit le coût complet, pas le tonnage : ni tonnes ni coût par tonne (aucune fuite)."""
    _rated(client, api, w)
    vehicle, rotations = _hauled(client, w)
    bridge = _weighbridge(client, w)
    for rotation in rotations:
        ticket = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(rotation, bridge))
        assert ticket.status_code == 201, ticket.text
    _work_order_with_labour(client, api, w.t, w.ops.headers, vehicle, 120, site="S1")

    ops = _row(client, w.ops.headers, vehicle)
    assert ops["total"] == "100000.00" and ops["total_status"] == "COMPLETE"
    assert ops["tonnes"] == "102.000" and ops["missions"] == 1
    assert ops["cost_per_tonne"] == "980.39"  # 100 000 / 102
    assert ops["cost_per_mission"] == "100000.00"

    chief = api.user(w.t, "WORKSHOP_CHIEF")
    hidden = _row(client, chief.headers, vehicle)
    assert hidden["total"] == "100000.00" and hidden["cost_per_mission"] == "100000.00"
    assert hidden["tonnes"] == "0.000" and hidden["cost_per_tonne"] is None
    assert not any("pesée" in m or "tonn" in m for m in hidden["missing"])


def test_cost_per_tonne_is_absent_while_a_completed_rotation_is_not_validly_weighed(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    """Rotation sans pesée valide (en attente ou absente) : pas zéro tonne, coût par tonne non calculé."""
    _rated(client, api, w)
    vehicle, rotations = _hauled(client, w)
    bridge = _weighbridge(client, w)
    measured = client.post(
        f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(rotations[0], bridge)
    )
    assert measured.status_code == 201, measured.text
    pending = client.post(
        f"{API}/weighing-tickets",
        headers=w.ops.headers,
        json=_ticket(rotations[1], bridge, source="MANUAL_DEGRADED", degraded_reason="POWER_OUTAGE"),
    )
    assert pending.status_code == 201, pending.text
    _work_order_with_labour(client, api, w.t, w.ops.headers, vehicle, 120, site="S1")

    # Une pesée valide, une en attente, une rotation non pesée.
    row = _row(client, w.ops.headers, vehicle)
    assert row["total"] == "100000.00" and row["tonnes"] == "34.000"
    assert row["cost_per_tonne"] is None  # et non 100 000 / 34 = 2 941,18
    assert row["cost_per_mission"] == "100000.00"

    # Troisième rotation pesée : la pesée dégradée reste en attente ⇒ toujours non calculé.
    third = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=_ticket(rotations[2], bridge))
    assert third.status_code == 201, third.text
    row = _row(client, w.ops.headers, vehicle)
    assert row["tonnes"] == "68.000" and row["cost_per_tonne"] is None  # et non 1 470,59

    # Pesée dégradée approuvée : tonnage entièrement mesuré (102 t).
    approver = api.user(w.t, "OPS_MANAGER")
    url = f"{API}/weighing-tickets/{pending.json()['weighing_ticket_id']}/approve"
    approved = client.post(url, headers=approver.headers, json={})
    assert approved.status_code == 200, approved.text
    row = _row(client, w.ops.headers, vehicle)
    assert row["tonnes"] == "102.000" and row["cost_per_tonne"] == "980.39"


def test_labour_day_is_counted_in_one_period_only_when_boundary_is_not_midnight(
    client: TestClient, api: Api
) -> None:
    """Deux périodes contiguës coupées à midi : la journée de main-d'œuvre n'est comptée qu'une fois."""
    t = api.tenant(sites=("MINE",))
    ops, vehicle, _, _ = _assigned_vehicle_and_driver(client, api, t)
    finance = api.user(t, "FINANCE")
    assert client.post(f"{API}/costs/labour-rates", headers=finance.headers, json=RATE).status_code == 201
    day = datetime.now(UTC).date() - timedelta(days=1)
    _work_order_with_labour(client, api, t, ops, vehicle, 120, performed_on=day)
    midnight = datetime.combine(day, time(0, 0), UTC)
    noon = midnight + timedelta(hours=12)

    def labour(start: datetime, end: datetime) -> Decimal:
        resp = client.get(
            f"{API}/costs/vehicles",
            headers=finance.headers,
            params={"from": start.isoformat(), "to": end.isoformat()},
        )
        assert resp.status_code == 200, resp.text
        row = next(v for v in resp.json()["vehicles"] if v["vehicle_id"] == vehicle)
        return Decimal(row["labour"]["amount"])

    before = labour(midnight - timedelta(days=1), noon)
    after = labour(noon, midnight + timedelta(days=1))
    assert before == Decimal("100000.00")
    assert after == Decimal("0")  # et non 100 000 une seconde fois
    assert before + after == labour(midnight - timedelta(days=1), midnight + timedelta(days=1))


def test_labour_days_follow_utc_midnight_in_half_open_period() -> None:
    """Une journée appartient à la période qui contient son minuit UTC : [début, fin), sans double compte."""
    from zoneinfo import ZoneInfo

    from app.costs.service import _labour_days

    d = date(2026, 3, 10)
    midnight = datetime(2026, 3, 10, tzinfo=UTC)
    # Bornes à minuit : comportement historique inchangé.
    assert _labour_days(midnight, midnight + timedelta(days=1)) == (d, d + timedelta(days=1))
    # Fin en cours de journée : la journée de fin est incluse ; début en cours de journée : exclue.
    assert _labour_days(midnight - timedelta(hours=6), midnight + timedelta(hours=12)) == (
        d,
        d + timedelta(days=1),
    )
    assert _labour_days(midnight + timedelta(hours=12), midnight + timedelta(days=1)) == (
        d + timedelta(days=1),
        d + timedelta(days=1),
    )
    # Borne exprimée dans un autre fuseau : même instant, même résultat.
    paris = datetime(2026, 3, 10, 1, 0, tzinfo=ZoneInfo("Europe/Paris"))  # = minuit UTC
    assert _labour_days(paris, paris + timedelta(days=1)) == (d, d + timedelta(days=1))


def test_ratio_is_absent_without_positive_quantity_or_usable_total() -> None:
    """Garanties : pas de division par zéro ni par une grandeur négative ; Decimal arrondi au centime."""
    total = Decimal("1600000.00")
    assert _ratio(total, "COMPLETE", Decimal("0")) is None
    assert _ratio(total, "COMPLETE", Decimal("-5")) is None
    assert _ratio(None, "PARTIAL", Decimal("10")) is None
    assert _ratio(total, "INSUFFICIENT", Decimal("10")) is None
    assert _ratio(total, "ESTIMATED", Decimal("3")) == Decimal("533333.33")
    # Total « partiel » : le coût unitaire est fourni, c'est un minimum (statut du total).
    assert _ratio(Decimal("100.00"), "PARTIAL", Decimal("0.001")) == Decimal("100000.00")
    assert isinstance(_ratio(total, "COMPLETE", Decimal("7")), Decimal)
