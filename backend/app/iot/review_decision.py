"""Append-only human decisions on a physical wheel review.

The review event itself is never updated. Each decision is a new row.
Replaying the same decision returns the existing row.

Responsibilities (P01-A, P01-B):
- QUALIFIED, ASSIGNED, REASSIGNED, RESOLVED: any holder of `iot.review.decide` on the review site.
- ASSIGNED, REASSIGNED: the assignee must be an active account of the tenant that itself holds
  `iot.review.decide` on the review site (tenant-wide or site grant).
- REASSIGNED (P01-B): repeatable until RESOLVED, with a mandatory reason (note). It names the
  assignment it replaces (`assignment_decision_id`): a stale value is refused (VERSION_CONFLICT),
  so two decision makers never silently overwrite each other.
- ACKNOWLEDGED: only the current assignee (last ASSIGNED/REASSIGNED), once per assignment.
- RESOLVED (P01-B): requires the current assignment to be acknowledged and a closed
  `resolution_code` in addition to the note.
"""

from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.audit.contracts import record
from app.authz.dependencies import Authorized, load_grants
from app.authz.principal import Principal, evaluate
from app.core.errors import AppError
from app.core.http import StrictModel
from app.identity.models import UserAccount
from app.iot.models import IoTSensor

ReviewCode = Literal[
    "SIGNAL_REVIEW",
    "INVALID_PRESSURE",
    "LOW_PRESSURE",
    "HIGH_PRESSURE",
    "INVALID_TEMPERATURE",
    "HIGH_TEMPERATURE",
    "LOOSENING_REVIEW",
]
ReviewAction = Literal["QUALIFIED", "ASSIGNED", "REASSIGNED", "ACKNOWLEDGED", "RESOLVED"]
# Liste fermée, identique à la contrainte ck_iot_review_decision_resolution_code (migration 0106).
ResolutionCode = Literal[
    "PRESSURE_CORRECTED",
    "TYRE_REPLACED",
    "WHEEL_RETIGHTENED",
    "SENSOR_FAULT_CONFIRMED",
    "FALSE_ALARM_VERIFIED",
    "REFERRED_TO_MAINTENANCE",
]
_ASSIGNING: frozenset[str] = frozenset({"ASSIGNED", "REASSIGNED"})


class ReviewDecisionCreate(StrictModel):
    measurement_id: UUID
    review_code: ReviewCode
    action: ReviewAction
    note: str = Field(min_length=1, max_length=500)
    assignee_user_id: UUID | None = None
    assignment_decision_id: UUID | None = None
    resolution_code: ResolutionCode | None = None


class WheelReviewDecision(BaseModel):
    decision_id: UUID
    measurement_id: UUID
    site_id: UUID
    review_code: ReviewCode
    action: ReviewAction
    assignee_user_id: UUID | None
    assignment_decision_id: UUID | None
    resolution_code: ResolutionCode | None
    note: str
    actor_user_id: UUID
    recorded_at: datetime


class _History:
    """Décisions d'une anomalie, lues sous le verrou consultatif de l'anomalie."""

    def __init__(self, rows: list[WheelReviewDecision]) -> None:
        self.single = {row.action: row for row in rows if row.action in ("QUALIFIED", "ASSIGNED", "RESOLVED")}
        self.reassigned = {row.assignment_decision_id: row for row in rows if row.action == "REASSIGNED"}
        self.acknowledged: dict[UUID | None, WheelReviewDecision] = {}
        for row in rows:
            if row.action == "ACKNOWLEDGED":
                # Prise en compte antérieure à 0106 (sans lien) : elle porte sur l'affectation initiale.
                target = row.assignment_decision_id
                if target is None and "ASSIGNED" in self.single:
                    target = self.single["ASSIGNED"].decision_id
                self.acknowledged[target] = row

    def current_assignment(self) -> WheelReviewDecision | None:
        current = self.single.get("ASSIGNED")
        while current is not None and current.decision_id in self.reassigned:
            current = self.reassigned[current.decision_id]
        return current

    def replay(self, body: ReviewDecisionCreate) -> WheelReviewDecision | Literal[False] | None:
        """Ligne déjà enregistrée pour cette demande, None si aucune, False si la demande la contredit."""
        if body.action == "REASSIGNED":
            existing = self.reassigned.get(body.assignment_decision_id)
        elif body.action == "ACKNOWLEDGED":
            current = self.current_assignment()
            existing = self.acknowledged.get(current.decision_id) if current is not None else None
        else:
            existing = self.single.get(body.action)
        if existing is None:
            return None
        same = (
            existing.note == body.note
            and existing.assignee_user_id == body.assignee_user_id
            and existing.resolution_code == body.resolution_code
        )
        return existing if same else False


def record_review_decision(auth: Authorized, body: ReviewDecisionCreate) -> WheelReviewDecision:
    if auth.scope.permission != "iot.review.decide":
        raise AppError("PERMISSION_DENIED")
    _check_fields(body)
    params = {"tenant": auth.tenant_id, "measurement": body.measurement_id, "code": body.review_code}
    visible = auth.db.execute(
        text(
            "SELECT site_id FROM iot_wheel_review_event "
            "WHERE tenant_id = :tenant AND measurement_id = :measurement AND review_code = :code"
        ),
        params,
    ).one_or_none()
    if visible is None or (not auth.scope.tenant_wide and visible.site_id not in auth.scope.site_ids):
        raise AppError("NOT_FOUND")
    auth.db.execute(
        text(
            "SELECT pg_advisory_xact_lock(hashtextextended("
            "CAST(:tenant AS text) || '/' || CAST(:measurement AS text) || '/' || :code, 14))"
        ),
        params,
    )
    if body.assignee_user_id is not None and not _eligible_assignee(
        auth, body.assignee_user_id, visible.site_id
    ):
        raise AppError("NOT_FOUND", details=[{"field": "assignee_user_id"}])
    history = _History(_existing(auth, body.measurement_id, body.review_code))
    replayed = history.replay(body)
    if replayed is False:
        # Pour REASSIGNED, l'affectation nommée a déjà été remplacée autrement : vue périmée.
        raise AppError("VERSION_CONFLICT" if body.action == "REASSIGNED" else "CONFLICT")
    if replayed is not None:
        return replayed
    assignment_decision_id = _check_transition(auth, body, history)
    decision_id = uuid4()
    recorded_at = auth.clock.now()
    try:
        with auth.db.begin_nested():
            auth.db.execute(
                text(
                    "INSERT INTO iot_wheel_review_decision ("
                    "decision_id, tenant_id, site_id, measurement_id, review_code, action, "
                    "assignee_user_id, assignment_decision_id, resolution_code, note, actor_user_id, "
                    "recorded_at"
                    ") VALUES ("
                    ":decision_id, :tenant, :site, :measurement, :code, :action, "
                    ":assignee, :assignment, :resolution, :note, :actor, :recorded_at)"
                ),
                {
                    "decision_id": decision_id,
                    "tenant": auth.tenant_id,
                    "site": visible.site_id,
                    "measurement": body.measurement_id,
                    "code": body.review_code,
                    "action": body.action,
                    "assignee": body.assignee_user_id,
                    "assignment": assignment_decision_id,
                    "resolution": body.resolution_code,
                    "note": body.note,
                    "actor": auth.user_id,
                    "recorded_at": recorded_at,
                },
            )
            after: dict[str, object] = {"action": body.action, "review_code": body.review_code}
            if assignment_decision_id is not None:
                after["assignment_decision_id"] = str(assignment_decision_id)
            if body.resolution_code is not None:
                after["resolution_code"] = body.resolution_code
            record(
                auth.db,
                tenant_id=auth.tenant_id,
                actor_user_id=auth.user_id,
                action="iot.review.decide",
                entity_type="iot_wheel_review_decision",
                entity_id=decision_id,
                site_id=visible.site_id,
                after=after,
            )
        auth.db.commit()
    except IntegrityError:
        raced = _History(_existing(auth, body.measurement_id, body.review_code)).replay(body)
        if raced:
            return raced
        raise AppError("VERSION_CONFLICT" if body.action == "REASSIGNED" else "CONFLICT") from None
    return WheelReviewDecision(
        decision_id=decision_id,
        measurement_id=body.measurement_id,
        site_id=visible.site_id,
        review_code=body.review_code,
        action=body.action,
        assignee_user_id=body.assignee_user_id,
        assignment_decision_id=assignment_decision_id,
        resolution_code=body.resolution_code,
        note=body.note,
        actor_user_id=auth.user_id,
        recorded_at=recorded_at,
    )


def _check_fields(body: ReviewDecisionCreate) -> None:
    """Chaque champ n'a de sens que pour une action : sa présence ailleurs est une erreur explicite."""
    expected = {
        "assignee_user_id": body.action in _ASSIGNING,
        "assignment_decision_id": body.action == "REASSIGNED",
        "resolution_code": body.action == "RESOLVED",
    }
    for field, required in expected.items():
        if (getattr(body, field) is not None) != required:
            raise AppError("VALIDATION_ERROR", details=[{"field": field}])


def _check_transition(auth: Authorized, body: ReviewDecisionCreate, history: _History) -> UUID | None:
    """Vérifie l'ordre du parcours ; renvoie l'affectation visée par REASSIGNED ou ACKNOWLEDGED."""
    if body.action == "QUALIFIED":
        return None
    if "QUALIFIED" not in history.single or (body.action != "ASSIGNED" and "ASSIGNED" not in history.single):
        raise AppError("CONFLICT")
    if body.action == "ASSIGNED":
        return None
    if "RESOLVED" in history.single:
        raise AppError("CONFLICT")
    current = history.current_assignment()
    assert current is not None  # ASSIGNED est présent
    if body.action == "REASSIGNED":
        if body.assignment_decision_id != current.decision_id:
            # L'affectation a changé depuis la lecture du demandeur : il doit recharger.
            raise AppError("VERSION_CONFLICT")
        if body.assignee_user_id == current.assignee_user_id:
            raise AppError("VALIDATION_ERROR", details=[{"field": "assignee_user_id"}])
        return current.decision_id
    if body.action == "ACKNOWLEDGED":
        if current.assignee_user_id != auth.user_id:
            # La prise en compte engage l'affectataire en cours : aucun autre décideur ne la déclare.
            raise AppError("IOT_REVIEW_NOT_ASSIGNEE")
        return current.decision_id
    if current.decision_id not in history.acknowledged:
        raise AppError("IOT_REVIEW_NOT_ACKNOWLEDGED")
    return None


def list_sensor_review_decisions(
    auth: Authorized, *, sensor_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[WheelReviewDecision]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    if start.utcoffset() is None or end.utcoffset() is None or start >= end or not 1 <= limit <= 500:
        raise AppError("VALIDATION_ERROR")
    if end.astimezone(UTC) - start.astimezone(UTC) > timedelta(days=31):
        raise AppError("VALIDATION_ERROR")
    query = select(IoTSensor.site_id).where(
        IoTSensor.tenant_id == auth.tenant_id, IoTSensor.sensor_id == sensor_id
    )
    if not auth.scope.tenant_wide:
        query = query.where(IoTSensor.site_id.in_(auth.scope.site_ids))
    site_id = auth.db.scalar(query)
    if site_id is None:
        raise AppError("NOT_FOUND")
    rows = auth.db.execute(
        text(
            "SELECT d.decision_id, d.measurement_id, d.site_id, d.review_code, d.action, "
            "d.assignee_user_id, d.assignment_decision_id, d.resolution_code, d.note, "
            "d.actor_user_id, d.recorded_at "
            "FROM iot_wheel_review_decision d "
            "JOIN iot_wheel_review_event e ON e.tenant_id = d.tenant_id "
            "AND e.measurement_id = d.measurement_id AND e.review_code = d.review_code "
            "AND e.site_id = d.site_id "
            "JOIN iot_wheel_measurement m ON m.tenant_id = e.tenant_id "
            "AND m.measurement_id = e.measurement_id AND m.site_id = e.site_id "
            "WHERE d.tenant_id = :tenant AND m.sensor_id = :sensor AND m.site_id = :site "
            "AND m.source_kind = 'PHYSICAL' "
            "AND e.evaluated_at >= :start AND e.evaluated_at < :end "
            "ORDER BY d.recorded_at, d.decision_id LIMIT :limit"
        ),
        {
            "tenant": auth.tenant_id,
            "sensor": sensor_id,
            "site": site_id,
            "start": start,
            "end": end,
            "limit": limit,
        },
    ).mappings()
    return [WheelReviewDecision.model_validate(dict(row)) for row in rows]


def _eligible_assignee(auth: Authorized, user_id: UUID, site_id: UUID) -> bool:
    """Compte actif du tenant détenant lui-même `iot.review.decide` sur le site de l'anomalie.

    Même réponse pour un compte étranger, inactif ou non habilité : aucun oracle sur les droits d'autrui.
    """
    active = auth.db.scalar(
        select(UserAccount.user_account_id).where(
            UserAccount.user_account_id == user_id,
            UserAccount.tenant_id == auth.tenant_id,
            UserAccount.status == "ACTIVE",
            UserAccount.anonymized_at.is_(None),
        )
    )
    if active is None:
        return False
    assignee = Principal(
        user_id=user_id,
        tenant_id=auth.tenant_id,
        tenant_kind=auth.principal.tenant_kind,
        session_id=auth.principal.session_id,
        grants=load_grants(auth.db, user_id, auth.clock),
    )
    scope = evaluate(assignee, "iot.review.decide")
    return scope is not None and scope.covers_site(site_id)


def _existing(auth: Authorized, measurement_id: UUID, review_code: str) -> list[WheelReviewDecision]:
    rows = auth.db.execute(
        text(
            "SELECT decision_id, measurement_id, site_id, review_code, action, "
            "assignee_user_id, assignment_decision_id, resolution_code, note, actor_user_id, recorded_at "
            "FROM iot_wheel_review_decision "
            "WHERE tenant_id = :tenant AND measurement_id = :measurement AND review_code = :code "
            "ORDER BY recorded_at, decision_id"
        ),
        {"tenant": auth.tenant_id, "measurement": measurement_id, "code": review_code},
    ).mappings()
    return [WheelReviewDecision.model_validate(dict(row)) for row in rows]
