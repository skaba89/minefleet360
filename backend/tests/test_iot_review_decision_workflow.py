"""P01-B : réaffectation tracée et clôture justifiée d'une anomalie de roue."""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Account, Api
from tests.test_iot_review_decision import Observation, _observation, _post


@dataclass
class Assigned:
    world: Observation
    workshop: Account
    hse: Account
    assignment_id: str


def _assigned(client: TestClient, api: Api) -> Assigned:
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    hse = api.user(world.tenant, "HSE", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    assigned = _post(client, local, world.measurement_id, "ASSIGNED", "Atelier", workshop.user_id)
    assert assigned.status_code == 200, assigned.text
    return Assigned(world, workshop, hse, assigned.json()["decision_id"])


def _reassign(
    client: TestClient,
    headers: dict[str, str] | None,
    ctx: Assigned,
    assignee: UUID,
    previous: str,
    note: str,
) -> Response:
    return _post(
        client,
        headers,
        ctx.world.measurement_id,
        "REASSIGNED",
        note,
        assignee,
        assignment_decision_id=previous,
    )


def _rows(tenant_id: UUID) -> list[dict[str, object]]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return [
            dict(row)
            for row in db.execute(
                text(
                    "SELECT decision_id, action, assignee_user_id, assignment_decision_id, resolution_code "
                    "FROM iot_wheel_review_decision WHERE tenant_id = :tenant "
                    "ORDER BY recorded_at, decision_id"
                ),
                {"tenant": tenant_id},
            ).mappings()
        ]


def test_reassignment_moves_acknowledgement_to_latest_assignee(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    local = world.local.headers
    measurement_id = world.measurement_id
    first_ack = _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Pris en compte")
    assert first_ack.status_code == 200, first_ack.text
    assert first_ack.json()["assignment_decision_id"] == ctx.assignment_id
    moved = _reassign(client, local, ctx, ctx.hse.user_id, ctx.assignment_id, "Relève de poste")
    assert moved.status_code == 200, moved.text
    reassigned = moved.json()
    assert reassigned["action"] == "REASSIGNED"
    assert reassigned["assignee_user_id"] == str(ctx.hse.user_id)
    assert reassigned["assignment_decision_id"] == ctx.assignment_id
    assert reassigned["actor_user_id"] == str(world.local.user_id)
    replay = _reassign(client, local, ctx, ctx.hse.user_id, ctx.assignment_id, "Relève de poste")
    assert replay.status_code == 200 and replay.json()["decision_id"] == reassigned["decision_id"]
    other_reason = _reassign(client, local, ctx, ctx.hse.user_id, ctx.assignment_id, "Autre motif")
    assert other_reason.status_code == 409 and other_reason.json()["code"] == "VERSION_CONFLICT"
    # La prise en compte de l'ancien affectataire ne vaut pas pour le nouveau.
    early = _post(client, local, measurement_id, "RESOLVED", "Trop tôt", resolution_code="PRESSURE_CORRECTED")
    assert early.status_code == 409 and early.json()["code"] == "IOT_REVIEW_NOT_ACKNOWLEDGED"
    former = _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Toujours moi")
    assert former.status_code == 403 and former.json()["code"] == "IOT_REVIEW_NOT_ASSIGNEE"
    admin = _post(client, world.admin.headers, measurement_id, "ACKNOWLEDGED", "Administrateur")
    assert admin.status_code == 403 and admin.json()["code"] == "IOT_REVIEW_NOT_ASSIGNEE"
    second_ack = _post(client, ctx.hse.headers, measurement_id, "ACKNOWLEDGED", "Relève prise en compte")
    assert second_ack.status_code == 200, second_ack.text
    assert second_ack.json()["assignment_decision_id"] == reassigned["decision_id"]
    ack_replay = _post(client, ctx.hse.headers, measurement_id, "ACKNOWLEDGED", "Relève prise en compte")
    assert ack_replay.json()["decision_id"] == second_ack.json()["decision_id"]
    # Retour à l'atelier : la chaîne continue depuis la dernière affectation, jamais depuis une ancienne.
    stale = _reassign(client, local, ctx, ctx.workshop.user_id, ctx.assignment_id, "Retour atelier")
    assert stale.status_code == 409 and stale.json()["code"] == "VERSION_CONFLICT"
    back = _reassign(
        client, ctx.hse.headers, ctx, ctx.workshop.user_id, reassigned["decision_id"], "Retour atelier"
    )
    assert back.status_code == 200, back.text
    third_ack = _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Reprise atelier")
    assert third_ack.status_code == 200, third_ack.text
    resolved = _post(
        client,
        local,
        measurement_id,
        "RESOLVED",
        "Pneu remplacé et contrôlé",
        resolution_code="TYRE_REPLACED",
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["resolution_code"] == "TYRE_REPLACED"
    after = _reassign(client, local, ctx, ctx.hse.user_id, back.json()["decision_id"], "Après clôture")
    assert after.status_code == 409 and after.json()["code"] == "CONFLICT"
    late_ack = _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Après clôture")
    assert late_ack.status_code == 409
    period = {"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"}
    listed = client.get(f"{API}/iot/sensors/{world.sensor_id}/review-decisions", headers=local, params=period)
    assert listed.status_code == 200, listed.text
    assert [row["action"] for row in listed.json()] == [
        "QUALIFIED",
        "ASSIGNED",
        "ACKNOWLEDGED",
        "REASSIGNED",
        "ACKNOWLEDGED",
        "REASSIGNED",
        "ACKNOWLEDGED",
        "RESOLVED",
    ]
    assert listed.json()[-1]["resolution_code"] == "TYRE_REPLACED"
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        audited = db.execute(
            text(
                "SELECT after_data FROM audit_event WHERE tenant_id = :tenant "
                "AND action = 'iot.review.decide' AND outcome = 'SUCCESS'"
            ),
            {"tenant": world.tenant.tenant_id},
        ).scalars()
        after_values = list(audited)
    assert len(after_values) == 8
    assert sum(1 for value in after_values if value.get("action") == "REASSIGNED") == 2
    assert any(value.get("resolution_code") == "TYRE_REPLACED" for value in after_values)


def test_reassignment_requires_reason_eligible_assignee_and_current_assignment(
    client: TestClient, api: Api
) -> None:
    world = _observation(client, api)
    local = world.local.headers
    measurement_id = world.measurement_id
    hse = api.user(world.tenant, "HSE", "SITE", "S1")
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    assert _post(client, local, measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    before = _post(
        client,
        local,
        measurement_id,
        "REASSIGNED",
        "Trop tôt",
        hse.user_id,
        assignment_decision_id=str(uuid4()),
    )
    assert before.status_code == 409 and before.json()["code"] == "CONFLICT"
    assigned = _post(client, local, measurement_id, "ASSIGNED", "Atelier", workshop.user_id)
    assert assigned.status_code == 200
    assignment_id = assigned.json()["decision_id"]
    ctx = Assigned(world, workshop, hse, assignment_id)
    blank = _reassign(client, local, ctx, hse.user_id, assignment_id, "   ")
    assert blank.status_code == 422
    no_target = _post(client, local, measurement_id, "REASSIGNED", "Sans cible", hse.user_id)
    assert no_target.status_code == 422 and no_target.json()["details"] == [
        {"field": "assignment_decision_id"}
    ]
    no_assignee = _post(
        client, local, measurement_id, "REASSIGNED", "Sans personne", assignment_decision_id=assignment_id
    )
    assert no_assignee.status_code == 422
    misplaced = _post(
        client, local, measurement_id, "QUALIFIED", "Pression basse", assignment_decision_id=assignment_id
    )
    assert misplaced.status_code == 422
    for ineligible in (world.driver, world.mechanic, world.remote, world.other.admin):
        refused = _reassign(client, local, ctx, ineligible.user_id, assignment_id, "Non habilité")
        assert refused.status_code == 404, refused.text
        assert refused.json()["code"] == "NOT_FOUND"
    same = _reassign(client, local, ctx, workshop.user_id, assignment_id, "Même personne")
    assert same.status_code == 422 and same.json()["details"] == [{"field": "assignee_user_id"}]
    unknown = _reassign(client, local, ctx, hse.user_id, str(uuid4()), "Affectation inconnue")
    assert unknown.status_code == 409 and unknown.json()["code"] == "VERSION_CONFLICT"
    qualified_id = _rows(world.tenant.tenant_id)[0]["decision_id"]
    not_assignment = _reassign(client, local, ctx, hse.user_id, str(qualified_id), "Pas une affectation")
    assert not_assignment.status_code == 409 and not_assignment.json()["code"] == "VERSION_CONFLICT"
    assert [row["action"] for row in _rows(world.tenant.tenant_id)] == ["QUALIFIED", "ASSIGNED"]


def test_reassignment_access_is_scoped(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    target = ctx.hse.user_id
    assert _reassign(client, None, ctx, target, ctx.assignment_id, "Anonyme").status_code == 401
    for forbidden in (world.driver, world.mechanic):
        refused = _reassign(client, forbidden.headers, ctx, target, ctx.assignment_id, "Rôle interdit")
        assert refused.status_code == 403, refused.text
    for outsider in (world.remote, world.other.admin):
        refused = _reassign(client, outsider.headers, ctx, target, ctx.assignment_id, "Hors périmètre")
        assert refused.status_code == 404, refused.text
    # L'affectataire en cours peut lui-même passer la main à un décideur habilité.
    handover = _reassign(client, ctx.workshop.headers, ctx, target, ctx.assignment_id, "Passation")
    assert handover.status_code == 200, handover.text
    assert [row["action"] for row in _rows(world.tenant.tenant_id)] == ["QUALIFIED", "ASSIGNED", "REASSIGNED"]


def test_resolution_requires_closed_code_and_prior_acknowledgement(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    local = world.local.headers
    measurement_id = world.measurement_id
    missing = _post(client, local, measurement_id, "RESOLVED", "Sans code")
    assert missing.status_code == 422 and missing.json()["details"] == [{"field": "resolution_code"}]
    invented = _post(client, local, measurement_id, "RESOLVED", "Code inventé", resolution_code="FIXED")
    assert invented.status_code == 422
    misplaced = _post(
        client,
        ctx.workshop.headers,
        measurement_id,
        "ACKNOWLEDGED",
        "Code égaré",
        resolution_code="TYRE_REPLACED",
    )
    assert misplaced.status_code == 422
    unacknowledged = _post(
        client, local, measurement_id, "RESOLVED", "Sans prise en compte", resolution_code="TYRE_REPLACED"
    )
    assert unacknowledged.status_code == 409
    assert unacknowledged.json()["code"] == "IOT_REVIEW_NOT_ACKNOWLEDGED"
    assert _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200
    for forbidden in (world.driver, world.mechanic):
        refused = _post(
            client, forbidden.headers, measurement_id, "RESOLVED", "Interdit", resolution_code="TYRE_REPLACED"
        )
        assert refused.status_code == 403
    for outsider in (world.remote, world.other.admin):
        refused = _post(
            client, outsider.headers, measurement_id, "RESOLVED", "Ailleurs", resolution_code="TYRE_REPLACED"
        )
        assert refused.status_code == 404
    resolved = _post(
        client,
        local,
        measurement_id,
        "RESOLVED",
        "Capteur défaillant",
        resolution_code="SENSOR_FAULT_CONFIRMED",
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["resolution_code"] == "SENSOR_FAULT_CONFIRMED"
    replay = _post(
        client,
        local,
        measurement_id,
        "RESOLVED",
        "Capteur défaillant",
        resolution_code="SENSOR_FAULT_CONFIRMED",
    )
    assert replay.status_code == 200 and replay.json()["decision_id"] == resolved.json()["decision_id"]
    changed = _post(
        client,
        local,
        measurement_id,
        "RESOLVED",
        "Capteur défaillant",
        resolution_code="FALSE_ALARM_VERIFIED",
    )
    assert changed.status_code == 409 and changed.json()["code"] == "CONFLICT"


_INSERT = text(
    "INSERT INTO iot_wheel_review_decision (decision_id, tenant_id, site_id, measurement_id, review_code, "
    "action, assignee_user_id, assignment_decision_id, resolution_code, note, actor_user_id, recorded_at) "
    "VALUES (:id, :tenant, :site, :measurement, 'LOW_PRESSURE', :action, :assignee, :assignment, "
    ":resolution, 'contrôle', :actor, :at)"
)


def test_database_enforces_reassignment_chain_and_resolution_code(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    tenant_id = world.tenant.tenant_id

    def insert(action: str, *, assignee=None, assignment=None, resolution=None) -> None:
        with new_session() as db:
            set_tenant_context(db, tenant_id)
            try:
                db.execute(
                    _INSERT,
                    {
                        "id": uuid4(),
                        "tenant": tenant_id,
                        "site": world.tenant.sites["S1"],
                        "measurement": world.measurement_id,
                        "action": action,
                        "assignee": assignee,
                        "assignment": assignment,
                        "resolution": resolution,
                        "actor": world.local.user_id,
                        "at": datetime(2026, 12, 9, tzinfo=UTC),
                    },
                )
                db.commit()
            finally:
                db.rollback()

    hse = ctx.hse.user_id
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_assignment"):
        insert("REASSIGNED", assignee=hse)
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_assignee"):
        insert("REASSIGNED", assignment=UUID(ctx.assignment_id))
    with pytest.raises(IntegrityError, match="fk_iot_review_decision__assignment"):
        insert("REASSIGNED", assignee=hse, assignment=uuid4())
    with pytest.raises(IntegrityError, match="uq_iot_review_decision_single_action"):
        insert("QUALIFIED")
    insert("REASSIGNED", assignee=hse, assignment=UUID(ctx.assignment_id))
    with pytest.raises(IntegrityError, match="uq_iot_review_decision_assignment_step"):
        insert("REASSIGNED", assignee=ctx.workshop.user_id, assignment=UUID(ctx.assignment_id))
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_resolution_required"):
        insert("RESOLVED")
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_resolution_code"):
        insert("RESOLVED", resolution="FIXED")
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_resolution_code"):
        insert("QUALIFIED", resolution="TYRE_REPLACED")
    with pytest.raises(IntegrityError, match="ck_iot_review_decision_action"):
        insert("REOPENED")
