"""Lot 13 : garanties du vivier de recommandation de dispatch, vérifiées sur une base réelle.

Données fictives et reproductibles. Le vivier est une aide à la décision : il ne doit jamais proposer
un engin indisponible, en maintenance, immobilisé, avec un conducteur suspendu, déjà occupé, ou hors
du site demandé, et il ne doit rien écrire (aucune affectation automatique).
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.assignment.contracts import AssignmentFacts
from app.authz.dependencies import Authorized
from app.authz.principal import Grant, Principal, evaluate
from app.core.clock import SystemClock
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch.smart_eta import RouteEstimate
from app.dispatch.smart_pool import eligible_pool
from app.dispatch.smart_recommendations import recommend_from_pool
from tests.conftest import Api
from tests.test_assignment import World, _driver_status, _vehicle_status, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _mission, _refs


def _auth(w: World, db, site: str = "S1") -> Authorized:  # type: ignore[no-untyped-def]  # noqa: F811
    principal = Principal(
        w.ops.user_id,
        w.t.tenant_id,
        "CUSTOMER",
        uuid.uuid4(),
        (Grant("OPS_MANAGER", "SITE", w.t.sites[site]),),
    )
    scope = evaluate(principal, "dispatch.mission.create")
    assert scope is not None
    return Authorized(principal, scope, db, SystemClock())


def _pool(w: World, site: str = "S1") -> list[AssignmentFacts]:  # noqa: F811
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        pool = eligible_pool(_auth(w, db, site), w.t.sites[site])
        db.rollback()
        return pool


def _count(w: World, table: str) -> int:  # noqa: F811
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        return int(db.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())  # noqa: S608 - constante


def test_pool_never_offers_unavailable_busy_or_foreign_vehicles(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    ready = _assignment(client, w)
    in_maintenance = _assignment(client, w)
    assert _vehicle_status(client, w, in_maintenance["vehicle_id"], "IN_MAINTENANCE").status_code == 200
    immobilized = _assignment(client, w)
    assert _vehicle_status(client, w, immobilized["vehicle_id"], "IMMOBILIZED").status_code == 200
    suspended = _assignment(client, w)
    body = {"status": "SUSPENDED", "suspension_reason_code": "HSE_DECISION"}
    assert _driver_status(client, w, suspended["driver_id"], body).status_code == 200
    busy = _assignment(client, w)
    assert _mission(client, w, busy, _refs(client, w)).status_code == 201
    planned = _assignment(client, w, start=datetime.now(UTC) + timedelta(days=1))
    other_site = _assignment(client, w, site="S2")
    other_tenant = api.tenant()
    assert other_tenant.tenant_id != w.t.tenant_id

    before = {table: _count(w, table) for table in ("vehicle_assignment", "mission", "audit_event")}
    offered = {str(facts.vehicle_assignment_id) for facts in _pool(w)}

    assert offered == {ready["vehicle_assignment_id"]}
    for excluded in (in_maintenance, immobilized, suspended, busy, planned, other_site):
        assert excluded["vehicle_assignment_id"] not in offered
    # Aucune écriture : ni affectation, ni mission, ni réservation implicite.
    assert {table: _count(w, table) for table in before} == before


def test_site_of_an_offered_vehicle_or_driver_cannot_drift(client: TestClient, w: World) -> None:  # noqa: F811
    """Le vivier filtre sur le site de l'affectation : il faut que l'engin et le conducteur y soient.

    Garantie vérifiée : la base refuse de déplacer un engin ou un conducteur tant qu'une affectation est
    ouverte (D-13, déclencheur `tg_site_change_guard`), même par une écriture SQL directe.
    """
    assignment = _assignment(client, w)
    for table, key in (("vehicle", "vehicle_id"), ("driver", "driver_id")):
        with new_session() as db:
            set_tenant_context(db, w.t.tenant_id)
            with pytest.raises(DBAPIError, match="site change refused"):
                db.execute(
                    text(f"UPDATE {table} SET site_id = :s WHERE {key} = :id"),  # noqa: S608 - constantes
                    {"s": w.t.sites["S2"], "id": uuid.UUID(assignment[key])},
                )
            db.rollback()
    assert {str(facts.vehicle_assignment_id) for facts in _pool(w)} == {assignment["vehicle_assignment_id"]}


def test_recommendation_from_real_pool_is_explained_and_only_advisory(client: TestClient, w: World) -> None:  # noqa: F811
    near = _assignment(client, w)
    far = _assignment(client, w)
    in_maintenance = _assignment(client, w)
    assert _vehicle_status(client, w, in_maintenance["vehicle_id"], "IN_MAINTENANCE").status_code == 200
    pool = _pool(w)
    now = datetime.now(UTC)
    destination = uuid.uuid4()

    def route(assignment: dict, seconds: int) -> RouteEstimate:  # type: ignore[type-arg]
        return RouteEstimate(
            w.t.tenant_id,
            w.t.sites["S1"],
            uuid.UUID(assignment["vehicle_id"]),
            destination,
            now - timedelta(seconds=20),
            now - timedelta(seconds=10),
            now,
            1500,
            seconds,
        )

    # Même une estimation très favorable ne fait pas recommander l'engin en maintenance.
    estimates = [route(near, 240), route(far, 600), route(in_maintenance, 30)]
    before = _count(w, "vehicle_assignment"), _count(w, "mission")
    result = recommend_from_pool(
        pool, estimates, tenant_id=w.t.tenant_id, site_id=w.t.sites["S1"], destination_id=destination, now=now
    )
    assert [str(c.assignment_id) for c in result] == [
        near["vehicle_assignment_id"],
        far["vehicle_assignment_id"],
    ]
    assert (_count(w, "vehicle_assignment"), _count(w, "mission")) == before
    for candidate in result:
        assert candidate.requires_human_validation is True
        assert candidate.reasons, "une recommandation doit porter des raisons lisibles"
    assert "Temps de trajet estimé : 4 min" in result[0].reasons
    assert "Temps de trajet estimé : 10 min" in result[1].reasons
