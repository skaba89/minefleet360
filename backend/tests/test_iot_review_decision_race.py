"""P01-C : courses PostgreSQL réelles sur une même décision d'anomalie de roue."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import Api
from tests.test_iot_review_decision import _observation, _post


def _race(client: TestClient, headers: dict[str, str], measurement_id, notes: tuple[str, str]):
    barrier = Barrier(2)

    def submit(note: str):
        barrier.wait(timeout=10)
        return _post(client, headers, measurement_id, "QUALIFIED", note)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, notes))


def _count(tenant_id) -> int:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return int(
            db.scalar(
                text("SELECT count(*) FROM iot_wheel_review_decision WHERE tenant_id = :tenant"),
                {"tenant": tenant_id},
            )
        )


def test_concurrent_conflicting_qualifications_keep_a_single_decision(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    results = _race(client, world.local.headers, world.measurement_id, ("Motif A", "Motif B"))
    assert sorted(result.status_code for result in results) == [200, 409]
    assert _count(world.tenant.tenant_id) == 1


def test_concurrent_identical_qualifications_are_idempotent(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    results = _race(client, world.local.headers, world.measurement_id, ("Même motif", "Même motif"))
    assert [result.status_code for result in results] == [200, 200], [r.text for r in results]
    assert results[0].json()["decision_id"] == results[1].json()["decision_id"]
    assert _count(world.tenant.tenant_id) == 1


def _race_calls(calls):
    """Lance deux appels HTTP au même instant (barrière) et renvoie leurs réponses dans l'ordre."""
    barrier = Barrier(2)

    def submit(call):
        barrier.wait(timeout=10)
        return call()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, calls))


def _actions(tenant_id) -> list[str]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return list(
            db.scalars(
                text(
                    "SELECT action FROM iot_wheel_review_decision WHERE tenant_id = :tenant "
                    "ORDER BY recorded_at, decision_id"
                ),
                {"tenant": tenant_id},
            )
        )


def _assigned_world(client: TestClient, api: Api):
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    hse = api.user(world.tenant, "HSE", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    assigned = _post(client, local, world.measurement_id, "ASSIGNED", "Atelier", workshop.user_id)
    assert assigned.status_code == 200, assigned.text
    return world, workshop, hse, assigned.json()["decision_id"]


def test_concurrent_conflicting_reassignments_keep_a_linear_chain(client: TestClient, api: Api) -> None:
    """P01-B : deux décideurs réaffectent la même affectation au même instant ; un seul l'emporte."""
    world, workshop, hse, assignment_id = _assigned_world(client, api)
    other = api.user(world.tenant, "OPS_MANAGER", "SITE", "S1")

    def reassign(headers, assignee, note):
        return lambda: _post(
            client,
            headers,
            world.measurement_id,
            "REASSIGNED",
            note,
            assignee,
            assignment_decision_id=assignment_id,
        )

    results = _race_calls(
        [
            reassign(world.local.headers, hse.user_id, "Vers HSE"),
            reassign(other.headers, other.user_id, "Vers moi"),
        ]
    )
    assert sorted(result.status_code for result in results) == [200, 409], [r.text for r in results]
    loser = next(result for result in results if result.status_code == 409)
    assert loser.json()["code"] == "VERSION_CONFLICT"
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED", "REASSIGNED"]
    assert workshop.user_id not in {hse.user_id, other.user_id}


def test_concurrent_identical_reassignments_are_idempotent(client: TestClient, api: Api) -> None:
    world, _workshop, hse, assignment_id = _assigned_world(client, api)

    def reassign():
        return _post(
            client,
            world.local.headers,
            world.measurement_id,
            "REASSIGNED",
            "Relève",
            hse.user_id,
            assignment_decision_id=assignment_id,
        )

    results = _race_calls([reassign, reassign])
    assert [result.status_code for result in results] == [200, 200], [r.text for r in results]
    assert results[0].json()["decision_id"] == results[1].json()["decision_id"]
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED", "REASSIGNED"]


def test_concurrent_resolution_and_reassignment_never_close_an_unacknowledged_assignment(
    client: TestClient, api: Api
) -> None:
    world, workshop, hse, assignment_id = _assigned_world(client, api)
    assert _post(client, workshop.headers, world.measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200

    def resolve():
        return _post(
            client,
            world.local.headers,
            world.measurement_id,
            "RESOLVED",
            "Pression corrigée",
            resolution_code="PRESSURE_CORRECTED",
        )

    def reassign():
        return _post(
            client,
            world.local.headers,
            world.measurement_id,
            "REASSIGNED",
            "Relève",
            hse.user_id,
            assignment_decision_id=assignment_id,
        )

    results = _race_calls([resolve, reassign])
    assert sorted(result.status_code for result in results) == [200, 409], [r.text for r in results]
    actions = _actions(world.tenant.tenant_id)
    assert actions in (
        ["QUALIFIED", "ASSIGNED", "ACKNOWLEDGED", "RESOLVED"],
        ["QUALIFIED", "ASSIGNED", "ACKNOWLEDGED", "REASSIGNED"],
    )
    if actions[-1] == "REASSIGNED":
        assert results[0].json()["code"] == "IOT_REVIEW_NOT_ACKNOWLEDGED"
    else:
        assert results[1].json()["code"] == "CONFLICT"
