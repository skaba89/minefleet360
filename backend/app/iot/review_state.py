"""État courant des observations d'un capteur, calculé en base sur TOUT l'historique des décisions.

La limite porte sur le nombre d'observations, jamais sur les décisions : un historique long ne peut
pas masquer la dernière affectation, la prise en compte ou la clôture. Même règle que l'écriture
(`review_decision._History`) : l'affectation en cours est celle qu'aucune réaffectation ne remplace.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select, text

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.identity.models import UserAccount
from app.iot.review_assignees import DECIDE, eligible_assignees, sensor_site_in_scope
from app.iot.review_decision import ResolutionCode, ReviewAction, check_window
from app.iot.review_projection import WheelReviewEvent


class WheelReviewState(WheelReviewEvent):
    # Dernière étape franchie ; None tant qu'aucune décision n'existe.
    status: ReviewAction | None
    # Nombre de décisions enregistrées : croît strictement, l'historique étant append-only.
    version: int
    last_decision_at: datetime | None
    # Affectation en cours : valeur attendue dans `assignment_decision_id` pour réaffecter.
    assignment_decision_id: UUID | None
    assignee_user_id: UUID | None
    acknowledged: bool
    resolution_code: ResolutionCode | None
    # Réservés aux décideurs du site (None sinon). `assignee_eligible` : droits ACTUELS de
    # l'affectataire, None sans affectation ouverte.
    assignee_display_name: str | None = None
    assignee_eligible: bool | None = None


class WheelReviewStates(BaseModel):
    items: list[WheelReviewState]
    # Vrai s'il existe, dans la période, des observations plus anciennes non renvoyées.
    truncated: bool
    # Vrai s'il reste, avant la période, des observations non clôturées : sortir de la période affichée
    # ne doit jamais faire oublier une anomalie ouverte.
    older_unresolved: bool


_UNRESOLVED = (
    "NOT EXISTS (SELECT 1 FROM iot_wheel_review_decision z WHERE z.tenant_id = e.tenant_id "
    "AND z.measurement_id = e.measurement_id AND z.review_code = e.review_code AND z.action = 'RESOLVED')"
)
_OLDER_UNRESOLVED = text(
    "SELECT EXISTS (SELECT 1 FROM iot_wheel_review_event e JOIN iot_wheel_measurement m "  # noqa: S608
    "ON m.tenant_id = e.tenant_id AND m.measurement_id = e.measurement_id AND m.site_id = e.site_id "
    "WHERE e.tenant_id = :tenant AND e.site_id = :site AND m.sensor_id = :sensor "
    f"AND m.source_kind = 'PHYSICAL' AND e.evaluated_at < :start AND {_UNRESOLVED})"
)
_STATES = text(
    "SELECT e.measurement_id, e.site_id, m.sensor_id, m.source_kind, "  # noqa: S608 - texte constant
    "m.measured_at, e.evaluated_at, "
    "e.review_code, h.version, h.last_decision_at, h.resolution_code, "
    "a.decision_id AS assignment_decision_id, a.assignee_user_id, COALESCE(k.acknowledged, false) "
    "AS acknowledged, CASE WHEN h.resolved THEN 'RESOLVED' WHEN k.acknowledged THEN 'ACKNOWLEDGED' "
    "WHEN a.action IS NOT NULL THEN a.action WHEN h.qualified THEN 'QUALIFIED' END AS status "
    "FROM (SELECT e.* FROM iot_wheel_review_event e JOIN iot_wheel_measurement m "
    "  ON m.tenant_id = e.tenant_id AND m.measurement_id = e.measurement_id AND m.site_id = e.site_id "
    "  WHERE e.tenant_id = :tenant AND e.site_id = :site AND m.sensor_id = :sensor "
    "  AND m.source_kind = 'PHYSICAL' AND e.evaluated_at < :end "
    "  AND (:unresolved_only OR e.evaluated_at >= :start) "
    f"  AND (NOT :unresolved_only OR {_UNRESOLVED}) "
    "  ORDER BY e.evaluated_at DESC, e.measurement_id, e.review_code LIMIT :fetched) e "
    "JOIN iot_wheel_measurement m ON m.tenant_id = e.tenant_id AND m.measurement_id = e.measurement_id "
    "AND m.site_id = e.site_id "
    "CROSS JOIN LATERAL (SELECT count(*) AS version, max(d.recorded_at) AS last_decision_at, "
    "  max(d.resolution_code) AS resolution_code, "
    "  COALESCE(bool_or(d.action = 'RESOLVED'), false) AS resolved, "
    "  COALESCE(bool_or(d.action = 'QUALIFIED'), false) AS qualified "
    "  FROM iot_wheel_review_decision d WHERE d.tenant_id = e.tenant_id "
    "  AND d.measurement_id = e.measurement_id AND d.review_code = e.review_code) h "
    "LEFT JOIN LATERAL (SELECT d.decision_id, d.action, d.assignee_user_id "
    "  FROM iot_wheel_review_decision d WHERE d.tenant_id = e.tenant_id "
    "  AND d.measurement_id = e.measurement_id AND d.review_code = e.review_code "
    "  AND d.action IN ('ASSIGNED', 'REASSIGNED') AND NOT EXISTS ("
    "    SELECT 1 FROM iot_wheel_review_decision r WHERE r.tenant_id = d.tenant_id "
    "    AND r.assignment_decision_id = d.decision_id AND r.action = 'REASSIGNED')) a ON true "
    # Prise en compte antérieure à 0106 (sans lien) : elle porte sur l'affectation initiale.
    "LEFT JOIN LATERAL (SELECT true AS acknowledged FROM iot_wheel_review_decision d "
    "  WHERE d.tenant_id = e.tenant_id AND d.measurement_id = e.measurement_id "
    "  AND d.review_code = e.review_code AND d.action = 'ACKNOWLEDGED' "
    "  AND (d.assignment_decision_id = a.decision_id "
    "    OR (d.assignment_decision_id IS NULL AND a.action = 'ASSIGNED')) LIMIT 1) k ON true "
    "ORDER BY e.evaluated_at DESC, e.measurement_id, e.review_code"
)


def list_sensor_review_states(
    auth: Authorized,
    *,
    sensor_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 100,
    unresolved_only: bool = False,
) -> WheelReviewStates:
    """`unresolved_only` : toutes les observations non clôturées jusqu'à `end`, sans borne de début."""
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    check_window(start, end, limit)
    site_id = sensor_site_in_scope(auth, sensor_id)
    params = {"tenant": auth.tenant_id, "site": site_id, "sensor": sensor_id, "start": start}
    rows = auth.db.execute(
        _STATES, {**params, "end": end, "fetched": limit + 1, "unresolved_only": unresolved_only}
    ).mappings()
    states = [WheelReviewState.model_validate(dict(row)) for row in rows]
    truncated = len(states) > limit
    del states[limit:]
    _describe_assignees(auth, site_id, states)
    older = not unresolved_only and bool(auth.db.execute(_OLDER_UNRESOLVED, params).scalar_one())
    return WheelReviewStates(items=states, truncated=truncated, older_unresolved=older)


def _describe_assignees(auth: Authorized, site_id: UUID, states: list[WheelReviewState]) -> None:
    """Nom et habilitation ACTUELLE de l'affectataire, pour les seuls décideurs du site.

    Un compte désactivé ou dont les droits ont été révoqués après l'affectation est signalé sans
    toucher à l'historique ; les simples lecteurs n'apprennent rien des droits d'autrui.
    """
    scope = evaluate(auth.principal, DECIDE)
    user_ids = {state.assignee_user_id for state in states if state.assignee_user_id is not None}
    if scope is None or not scope.covers_site(site_id) or not user_ids:
        return
    names = {
        row.user_account_id: row.display_name
        for row in auth.db.execute(
            select(UserAccount.user_account_id, UserAccount.display_name).where(
                UserAccount.tenant_id == auth.tenant_id, UserAccount.user_account_id.in_(user_ids)
            )
        )
    }
    eligible = {person.user_account_id for person in eligible_assignees(auth, site_id, user_ids)}
    for state in states:
        if state.assignee_user_id is not None:
            state.assignee_display_name = names.get(state.assignee_user_id)
            if state.status != "RESOLVED":
                state.assignee_eligible = state.assignee_user_id in eligible
