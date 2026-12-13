"""Décideurs habilités sur un site : règle unique de l'affectation, de l'annuaire et de l'état courant.

Un affectataire est un compte actif du tenant détenant lui-même `iot.review.decide` sur le site
(attribution à l'échelle du tenant ou sur ce site). La règle passe par `evaluate` et la matrice :
elle ne peut pas diverger de celle qui autorisera ensuite la personne à décider.
"""

from collections.abc import Collection
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.authz.dependencies import Authorized, active_assignment
from app.authz.matrix import load_matrix
from app.authz.principal import Grant, Principal, evaluate
from app.core.errors import AppError
from app.identity.models import UserAccount, UserRoleAssignment
from app.iot.models import IoTSensor

DECIDE = "iot.review.decide"


class ReviewAssignee(BaseModel):
    user_account_id: UUID
    display_name: str


class ReviewAssigneeDirectory(BaseModel):
    items: list[ReviewAssignee]
    truncated: bool


def sensor_site_in_scope(auth: Authorized, sensor_id: UUID) -> UUID:
    """Site du capteur ; même 404 pour un capteur inconnu, d'un autre site ou d'un autre tenant."""
    query = select(IoTSensor.site_id).where(
        IoTSensor.tenant_id == auth.tenant_id, IoTSensor.sensor_id == sensor_id
    )
    if not auth.scope.tenant_wide:
        query = query.where(IoTSensor.site_id.in_(auth.scope.site_ids))
    site_id = auth.db.scalar(query)
    if site_id is None:
        raise AppError("NOT_FOUND")
    return site_id


def eligible_assignees(
    auth: Authorized, site_id: UUID, user_ids: Collection[UUID] | None = None
) -> list[ReviewAssignee]:
    """Décideurs habilités sur le site, par nom ; restreints à `user_ids` si fourni."""
    query = (
        select(
            UserAccount.user_account_id,
            UserAccount.display_name,
            UserRoleAssignment.role_code,
            UserRoleAssignment.scope_type,
            UserRoleAssignment.site_id,
        )
        .join(UserRoleAssignment, UserRoleAssignment.user_account_id == UserAccount.user_account_id)
        .where(
            UserAccount.tenant_id == auth.tenant_id,
            UserAccount.status == "ACTIVE",
            UserAccount.anonymized_at.is_(None),
            UserRoleAssignment.tenant_id == auth.tenant_id,
            # Préfiltre de volume seulement : `evaluate` reste seul juge de la portée.
            UserRoleAssignment.role_code.in_(load_matrix().permissions[DECIDE].grants),
            *active_assignment(auth.clock.now()),
        )
        .order_by(UserAccount.display_name, UserAccount.user_account_id)
    )
    if user_ids is not None:
        query = query.where(UserAccount.user_account_id.in_(user_ids))
    names: dict[UUID, str] = {}
    grants: dict[UUID, list[Grant]] = {}
    for row in auth.db.execute(query):
        names[row.user_account_id] = row.display_name
        grants.setdefault(row.user_account_id, []).append(Grant(row.role_code, row.scope_type, row.site_id))
    eligible: list[ReviewAssignee] = []
    for user_id, name in names.items():
        scope = evaluate(
            Principal(
                user_id=user_id,
                tenant_id=auth.tenant_id,
                tenant_kind=auth.principal.tenant_kind,
                session_id=auth.principal.session_id,
                grants=tuple(grants[user_id]),
            ),
            DECIDE,
        )
        if scope is not None and scope.covers_site(site_id):
            eligible.append(ReviewAssignee(user_account_id=user_id, display_name=name))
    return eligible


def list_review_assignees(auth: Authorized, *, sensor_id: UUID, limit: int) -> ReviewAssigneeDirectory:
    if auth.scope.permission != DECIDE:
        raise AppError("PERMISSION_DENIED")
    eligible = eligible_assignees(auth, sensor_site_in_scope(auth, sensor_id))
    return ReviewAssigneeDirectory(items=eligible[:limit], truncated=len(eligible) > limit)
