"""Entrées du moteur de répartition lues en base : PostgreSQL réel, RLS, isolation entre tenants (lot 11).

Montants FICTIFS (tarif de démonstration, taux horaire de test) : ils vérifient la chaîne de calcul.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient

from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.core.clock import SystemClock
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.finance.allocation import (
    DRIVERS,
    AllocationInputs,
    Driver,
    Method,
    allocate,
    contract_margins,
    read_inputs,
)
from tests.conftest import API, Api
from tests.test_assignment import World
from tests.test_finance_revenue import _billable, _trip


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


def _labour(client: TestClient, api: Api, w: World, vehicle: str, minutes: int) -> None:
    """Une heure de main-d'œuvre à 50 000 GNF/h (taux de test) sur un OT de l'engin."""
    finance = api.user(w.t, "FINANCE")
    rate = client.post(
        f"{API}/costs/labour-rates",
        headers=finance.headers,
        json={"hourly_rate": "50000.00", "currency": "GNF", "valid_from": "2026-01-01"},
    )
    assert rate.status_code == 201, rate.text
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    mechanic = api.user(w.t, "MECHANIC", "SITE", "S1")
    order = client.post(
        f"{API}/work-orders",
        headers=w.ops.headers,
        json={"vehicle_id": vehicle, "symptom_code": "ENGINE", "priority": "HIGH"},
    )
    assert order.status_code == 201, order.text
    url = f"{API}/work-orders/{order.json()['work_order_id']}"
    for headers, kind, body in (
        (chief.headers, "decision", {"action": "APPROVE"}),
        (chief.headers, "decision", {"action": "ASSIGN", "assigned_to": str(mechanic.user_id)}),
        (mechanic.headers, "progress", {"action": "START"}),
    ):
        version = client.get(url, headers=chief.headers).headers["ETag"]
        done = client.post(f"{url}/{kind}", headers={**headers, "If-Match": version}, json=body)
        assert done.status_code == 200, done.text
    labour = client.post(
        f"{url}/labour",
        headers=mechanic.headers,
        json={"minutes": minutes, "performed_on": date.today().isoformat()},
    )
    assert labour.status_code == 201, labour.text


def _read(
    api: Api,
    w: World,
    sites: frozenset[uuid.UUID] | None = None,
    drivers: tuple[Driver, ...] = ("TONNES", "ROTATIONS"),
) -> AllocationInputs:
    finance = api.user(w.t, "FINANCE")
    principal = Principal(
        finance.user_id, w.t.tenant_id, "CUSTOMER", finance.user_id, (Grant("FINANCE", "TENANT", None),)
    )
    scope = evaluate(principal, "finance.revenue.read")
    assert scope is not None
    end = datetime.now(UTC) + timedelta(minutes=1)
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        auth = Authorized(principal, scope, db, SystemClock())
        return read_inputs(auth, start=end - timedelta(days=30), end=end, sites=sites, drivers=drivers)


def test_read_inputs_feed_a_contract_margin_and_stay_inside_the_tenant(client: TestClient, api: Api) -> None:
    """Tenant A : contrat à la tonne (25 000 GNF/t, fictif), 34 t pesées → revenu 850 000,00 ; 1 h de
    main-d'œuvre à 50 000 GNF/h sur l'engin → coût 50 000,00 affecté au contrat ; marge 800 000,00 COMPLETE.
    Tenant B : même scénario ; aucune de ses lignes n'apparaît chez A, et réciproquement."""
    a, b = _world(client, api), _world(client, api)
    contract_a = _billable(client, a, api, {"basis": "TONNE", "unit_price": "25000.0000"})
    mission_a = _trip(client, a, contract_a, weigh={})
    vehicle_a = client.get(f"{API}/missions/{mission_a}", headers=a.ops.headers).json()["vehicle_id"]
    _labour(client, api, a, vehicle_a, 60)
    contract_b = _billable(client, b, api, {"basis": "TONNE", "unit_price": "25000.0000"})
    mission_b = _trip(client, b, contract_b, weigh={})
    vehicle_b = client.get(f"{API}/missions/{mission_b}", headers=b.ops.headers).json()["vehicle_id"]
    _labour(client, api, b, vehicle_b, 30)

    inputs = _read(api, a)
    (activity,) = inputs.activity
    assert (activity.mission_id, activity.contract_id, activity.vehicle_id) == (
        mission_a,
        contract_a,
        vehicle_a,
    )
    assert (activity.tonnes, activity.rotations, activity.hours) == (Decimal("34"), Decimal("1"), None)
    (labour,) = [c for c in inputs.costs if c.component == "LABOUR"]
    assert (labour.vehicle_id, labour.amount, labour.currency) == (vehicle_a, Decimal("50000.00"), "GNF")
    (revenue,) = inputs.revenues
    assert (revenue.contract_id, revenue.amount, revenue.status) == (
        contract_a,
        Decimal("850000.00"),
        "COMPLETE",
    )

    result = allocate(
        inputs.costs, inputs.activity, Method.of({"TONNES": 1}), vehicle_totals=inputs.vehicle_totals
    )
    (line,) = result.lines
    assert (line.target, line.amount, line.missions) == (contract_a, Decimal("50000.00"), (mission_a,))
    (margin,) = contract_margins(result, inputs.revenues)
    assert (margin.status, margin.margin) == ("COMPLETE", Decimal("800000.00"))

    # Isolation : rien de B chez A, rien de A chez B, et un site hors périmètre ne rend rien.
    seen_a = {*map(str, inputs.costs), *map(str, inputs.activity), *map(str, inputs.revenues)}
    for foreign in (contract_b, mission_b, vehicle_b):
        assert not any(foreign in s for s in seen_a)
    inputs_b = _read(api, b)
    assert [x.mission_id for x in inputs_b.activity] == [mission_b]
    assert {c.vehicle_id for c in inputs_b.costs} == {vehicle_b}
    assert [r.contract_id for r in inputs_b.revenues] == [contract_b]
    empty = _read(api, a, frozenset({a.t.sites["S2"]}))
    assert (empty.activity, empty.revenues) == ((), ())
    assert all(c.vehicle_id != vehicle_a for c in empty.costs)


def test_unweighed_or_unmetered_missions_give_an_unknown_base(client: TestClient, api: Api) -> None:
    """Rotation livrée sans pesée : tonnes INCONNUES (pas zéro) ; aucun relevé de compteur : heures et km
    inconnus. Le coût de l'engin reste alors « non affecté » (base incomplète), jamais réparti au hasard."""
    w = _world(client, api)
    contract = _billable(client, w, api, {"basis": "MISSION", "unit_price": "500000.0000"})
    mission = _trip(client, w, contract)
    vehicle = client.get(f"{API}/missions/{mission}", headers=w.ops.headers).json()["vehicle_id"]
    _labour(client, api, w, vehicle, 60)
    inputs = _read(api, w, drivers=DRIVERS)
    (activity,) = inputs.activity
    assert (activity.tonnes, activity.hours, activity.km, activity.rotations) == (
        None,
        None,
        None,
        Decimal("1"),
    )
    for driver in DRIVERS[:3]:
        result = allocate(inputs.costs, inputs.activity, Method.of({driver: 1}))
        assert result.lines == () and [u.reason for u in result.unallocated] == ["INCOMPLETE_BASE"]
    by_rotation = allocate(inputs.costs, inputs.activity, Method.of({"ROTATIONS": 1}))
    assert [(ln.target, ln.amount) for ln in by_rotation.lines] == [(contract, Decimal("50000.00"))]
