"""P01-C : courses PostgreSQL réelles sur une même décision d'anomalie de roue."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import Api
from tests.test_iot_review_decision import _observation, _post
from tests.test_iot_review_state import revoke_roles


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
    barrier = Barrier(len(calls))

    def submit(call):
        barrier.wait(timeout=10)
        return call()

    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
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


def _lose_response(client: TestClient, monkeypatch: pytest.MonkeyPatch, call) -> None:
    """Le serveur traite et valide la requête, mais la réponse n'atteint jamais l'appelant."""
    transport = client._transport
    delivered: list[int] = []

    def handle(request: httpx.Request) -> httpx.Response:
        response = type(transport).handle_request(transport, request)
        delivered.append(response.status_code)
        raise httpx.ReadError("réponse perdue", request=request)

    with monkeypatch.context() as patch:
        patch.setattr(transport, "handle_request", handle)
        with pytest.raises(httpx.ReadError):
            call()
    assert delivered == [200]


def test_lost_assignment_response_can_be_resent_after_the_assignee_lost_rights(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200

    def assign(note: str = "Atelier"):
        return _post(client, local, world.measurement_id, "ASSIGNED", note, workshop.user_id)

    _lose_response(client, monkeypatch, assign)
    first = assign()
    assert first.status_code == 200, first.text
    revoke_roles(client, world.tenant, workshop.user_id)
    resent = assign()
    assert resent.status_code == 200, resent.text
    assert resent.json() == first.json()
    # Une demande différente n'est pas un rejeu : elle est jugée sur les droits actuels.
    assert assign("Autre motif").status_code == 404
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED"]


def test_lost_reassignment_response_can_be_resent_after_the_chain_moved_on(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    world, workshop, hse, assignment_id = _assigned_world(client, api)

    def reassign(assignee=hse.user_id, previous=assignment_id, note="Relève"):
        return _post(
            client,
            world.local.headers,
            world.measurement_id,
            "REASSIGNED",
            note,
            assignee,
            assignment_decision_id=previous,
        )

    _lose_response(client, monkeypatch, reassign)
    recorded = reassign()
    assert recorded.status_code == 200, recorded.text
    assert reassign(workshop.user_id, recorded.json()["decision_id"], "Retour").status_code == 200
    resent = reassign()
    assert resent.status_code == 200 and resent.json() == recorded.json()
    divergent = reassign(note="Autre motif")
    assert divergent.status_code == 409 and divergent.json()["code"] == "VERSION_CONFLICT"
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED", "REASSIGNED", "REASSIGNED"]


@pytest.mark.parametrize("identical", [True, False])
def test_concurrent_first_assignments_keep_a_single_assignment(
    client: TestClient, api: Api, identical: bool
) -> None:
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    hse = api.user(world.tenant, "HSE", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    results = _race_calls(
        [
            lambda: _post(client, local, world.measurement_id, "ASSIGNED", "Poste", workshop.user_id),
            lambda: _post(
                client,
                local,
                world.measurement_id,
                "ASSIGNED",
                "Poste",
                workshop.user_id if identical else hse.user_id,
            ),
        ]
    )
    codes = sorted(result.status_code for result in results)
    assert codes == ([200, 200] if identical else [200, 409]), [r.text for r in results]
    if identical:
        assert results[0].json()["decision_id"] == results[1].json()["decision_id"]
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED"]


@pytest.mark.parametrize("identical", [True, False])
def test_concurrent_resolutions_keep_a_single_closure(client: TestClient, api: Api, identical: bool) -> None:
    world, workshop, _hse, _assignment_id = _assigned_world(client, api)
    assert _post(client, workshop.headers, world.measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200

    def resolve(code: str):
        return lambda: _post(
            client, world.local.headers, world.measurement_id, "RESOLVED", "Contrôlé", resolution_code=code
        )

    other = "TYRE_REPLACED" if identical else "FALSE_ALARM_VERIFIED"
    results = _race_calls([resolve("TYRE_REPLACED"), resolve(other)])
    codes = sorted(result.status_code for result in results)
    assert codes == ([200, 200] if identical else [200, 409]), [r.text for r in results]
    if identical:
        assert results[0].json()["decision_id"] == results[1].json()["decision_id"]
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED", "ACKNOWLEDGED", "RESOLVED"]


def test_concurrent_reassignment_acknowledgement_and_resolution_stay_consistent(
    client: TestClient, api: Api
) -> None:
    """Trois transactions simultanées : quel que soit l'ordre, aucune clôture sans prise en compte."""
    world, workshop, hse, assignment_id = _assigned_world(client, api)
    local = world.local.headers
    measurement_id = world.measurement_id
    results = _race_calls(
        [
            lambda: _post(
                client,
                local,
                measurement_id,
                "REASSIGNED",
                "Relève",
                hse.user_id,
                assignment_decision_id=assignment_id,
            ),
            lambda: _post(client, workshop.headers, measurement_id, "ACKNOWLEDGED", "Vu"),
            lambda: _post(
                client, local, measurement_id, "RESOLVED", "Corrigé", resolution_code="PRESSURE_CORRECTED"
            ),
        ]
    )
    reassigned, acknowledged, resolved = (result.status_code for result in results)
    outcome = (reassigned, acknowledged, resolved)
    steps = _actions(world.tenant.tenant_id)[2:]
    expected = {
        (200, 200, 409): ["ACKNOWLEDGED", "REASSIGNED"],
        (200, 403, 409): ["REASSIGNED"],
        (409, 200, 200): ["ACKNOWLEDGED", "RESOLVED"],
    }
    assert outcome in expected, [r.text for r in results]
    assert steps == expected[outcome]


def test_concurrent_rights_revocation_never_leaves_an_unflagged_assignee(
    client: TestClient, api: Api
) -> None:
    """L'affectation passe avant la révocation (et l'état le signale) ou elle est refusée."""
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    assigned, _ = _race_calls(
        [
            lambda: _post(client, local, world.measurement_id, "ASSIGNED", "Atelier", workshop.user_id),
            lambda: revoke_roles(client, world.tenant, workshop.user_id),
        ]
    )
    assert assigned.status_code in (200, 404), assigned.text
    (state,) = client.get(
        f"/api/v1/iot/sensors/{world.sensor_id}/review-states",
        headers=local,
        params={"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"},
    ).json()["items"]
    if assigned.status_code == 200:
        assert (state["status"], state["assignee_eligible"]) == ("ASSIGNED", False)
    else:
        assert (state["status"], state["assignee_user_id"]) == ("QUALIFIED", None)


def test_decision_maker_losing_rights_can_no_longer_decide(client: TestClient, api: Api) -> None:
    world, _workshop, hse, assignment_id = _assigned_world(client, api)
    revoke_roles(client, world.tenant, world.local.user_id)
    refused = _post(
        client,
        world.local.headers,
        world.measurement_id,
        "REASSIGNED",
        "Relève",
        hse.user_id,
        assignment_decision_id=assignment_id,
    )
    assert refused.status_code == 403, refused.text
    assert _actions(world.tenant.tenant_id) == ["QUALIFIED", "ASSIGNED"]
