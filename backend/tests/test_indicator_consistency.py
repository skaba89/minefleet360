"""Un même indicateur donne la même valeur dans tous les modules (docs/INDICATORS.md)."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.fleet.contracts import VehicleRef
from app.maintenance.reliability import (
    VehicleReliability,
    _Operating,
    _operating_totals,
    _operating_view,
)
from app.partners.models import Subcontractor
from app.partners.router import _aggregate
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_maintenance_reliability import T1, _hour_meter, _hour_meter_at, _t1
from tests.test_weighing import _ticket, _weighbridge


def _both(
    client: TestClient,
    w: World,  # noqa: F811
    vehicle: str,
    params: dict[str, str],
) -> tuple[dict, dict]:  # type: ignore[type-arg]
    """(coût complet, fiabilité) du même engin sur la même période, lus par le même compte."""
    rows = []
    for path in ("costs/vehicles", "maintenance/reliability"):
        resp = client.get(f"{API}/{path}", headers=w.ops.headers, params=params)
        assert resp.status_code == 200, resp.text
        rows.append(next(r for r in resp.json()["vehicles"] if r["vehicle_id"] == vehicle))
    return rows[0], rows[1]


def test_operating_hours_ignore_meter_resets_everywhere(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    upward, same_instant = _vehicle(client, w), _vehicle(client, w)
    # Compteur remplacé par un compteur d'occasion déjà à 500 h : 390 h n'ont jamais été travaillées.
    _hour_meter(
        w,
        upward,
        chief,
        [(10, 100.0, None), (30, 110.0, None), (40, 500.0, "METER_REPLACED"), (70, 515.0, None)],
    )
    # Dernier relevé et remise à zéro au même instant, dans cet ordre de saisie.
    _hour_meter(w, same_instant, chief, [(10, 1000.0, None), (60, 1040.0, None)])
    _hour_meter(w, same_instant, chief, [(60, 0.0, "METER_REPLACED")])
    _hour_meter(w, same_instant, chief, [(80, 5.0, None)])
    params = {"from": T1.isoformat(), "to": _t1(100).isoformat()}
    for vehicle, expected in ((upward, "25"), (same_instant, "45")):
        cost, reliability = _both(client, w, vehicle, params)
        assert Decimal(reliability["operating_hours"]) == Decimal(expected)
        assert Decimal(cost["hours"]) == Decimal(expected)


def test_no_unit_cost_without_any_recorded_expense(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    _hour_meter(w, vehicle, api.user(w.t, "WORKSHOP_CHIEF"), [(10, 100.0, None), (60, 130.0, None)])
    cost, _ = _both(client, w, vehicle, {"from": T1.isoformat(), "to": _t1(100).isoformat()})
    assert Decimal(cost["hours"]) == 30
    # 30 h travaillées sans dépense saisie : coût horaire inconnu, pas « 0 par heure ».
    assert cost["cost_per_hour"] is None


def test_measured_tonnage_is_the_same_everywhere(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    started = datetime.now(UTC)
    assignment = _assignment(client, w)
    vehicle = assignment["vehicle_id"]
    mid = _mission(client, w, assignment, _refs(client, w)).json()["mission_id"]
    assert _event(client, w, mid, "DEPARTED").status_code == 200
    for event in ("ARRIVED_LOADING", "LOADED", "ARRIVED_UNLOADING", "UNLOADED", "ARRIVED_LOADING", "LOADED"):
        assert _event(client, w, mid, event).status_code == 200, event
    rotations = client.get(f"{API}/missions/{mid}", headers=w.ops.headers).json()["rotations"]
    bridge = _weighbridge(client, w)
    params = {
        "from": (started - timedelta(days=3)).isoformat(),
        "to": (started + timedelta(days=1)).isoformat(),
    }
    recorder = api.user(w.t, "WORKSHOP_CHIEF")

    def tonnages() -> set[Decimal]:
        cost, reliability = _both(client, w, vehicle, params)
        dispatch = client.get(
            f"{API}/dispatch-indicators",
            headers=w.ops.headers,
            params={"period_start": params["from"], "period_end": params["to"]},
        )
        assert dispatch.status_code == 200, dispatch.text
        kg = sum(r["measured_net_kg"] for r in dispatch.json()["rows"])
        return {Decimal(cost["tonnes"]), Decimal(reliability["measured_tonnes"]), Decimal(kg) / 1000}

    for rotation, number in zip(rotations, ("PB-COH-1", "PB-COH-2"), strict=True):
        body = {**_ticket(rotation["rotation_id"], bridge), "ticket_number": number}
        weighed = client.post(f"{API}/weighing-tickets", headers=w.ops.headers, json=body)
        assert weighed.status_code == 201, weighed.text
    # La seconde rotation est pesée mais pas encore déchargée : rien n'est transporté à ce stade.
    _hour_meter_at(w, vehicle, recorder, [(started - timedelta(hours=20), 100.0), (datetime.now(UTC), 110.0)])
    assert tonnages() == {Decimal("34")}
    for event in ("ARRIVED_UNLOADING", "UNLOADED"):
        assert _event(client, w, mid, event).status_code == 200, event
    _hour_meter_at(w, vehicle, recorder, [(datetime.now(UTC), 110.0)])
    assert tonnages() == {Decimal("68")}


def _row(measured: _Operating) -> VehicleReliability:
    ref = VehicleRef(vehicle_id=_ID, site_id=_ID, fleet_number="CAM-1", status="AVAILABLE")
    view = _operating_view(measured, timedelta(hours=100))
    return VehicleReliability(
        **{k: getattr(ref, k) for k in ("vehicle_id", "site_id", "fleet_number")},
        vehicle_status=ref.status,
        service_hours=Decimal(100),
        service_dates_conflict=False,
        failures=0,
        closed_corrective=0,
        open_work_orders=0,
        downtime_hours=Decimal(0),
        availability_percent=Decimal(100),
        mttr_hours=None,
        mtbf_hours=None,
        labour_hours=Decimal(0),
        parts_cost_known=None,
        parts_cost_complete=True,
        **vars(view),
    )


_ID = uuid.UUID(int=1)


def test_subcontractor_productivity_matches_the_fleet_total() -> None:
    """Un engin pesé dont le compteur n'a pas avancé ne gonfle pas les tonnes par heure."""
    day = timedelta(hours=24)
    metered = [
        _Operating(Decimal(10), day, day, 0, False, measured_kg=100_000),
        _Operating(Decimal(0), day, day, 0, False, measured_kg=50_000),
    ]
    fleet = _operating_totals(metered)
    partner = _aggregate(
        Subcontractor(subcontractor_id=_ID, code="ST-1", legal_name="Fictif", status="ACTIVE"),
        [_row(m) for m in metered],
    )
    assert fleet.tonnes_per_operating_hour == Decimal("10.00")
    assert partner.tonnes_per_operating_hour == fleet.tonnes_per_operating_hour
    assert partner.measured_tonnes == fleet.measured_tonnes
