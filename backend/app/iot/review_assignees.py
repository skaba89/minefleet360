"""Décideurs habilités sur un site : règle unique de l'affectation, de l'annuaire et de l'état courant.

Un affectataire est un compte actif du tenant détenant lui-même `iot.review.decide` sur le site
(attribution à l'échelle du tenant ou sur ce site) : voir `authz.holders`.
"""

from collections.abc import Collection
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.authz.holders import permission_holders
from app.core.errors import AppError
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
    return [
        ReviewAssignee(user_account_id=person.user_account_id, display_name=person.display_name)
        for person in permission_holders(auth, DECIDE, site_id, user_ids)
    ]


def list_review_assignees(auth: Authorized, *, sensor_id: UUID, limit: int) -> ReviewAssigneeDirectory:
    if auth.scope.permission != DECIDE:
        raise AppError("PERMISSION_DENIED")
    eligible = eligible_assignees(auth, sensor_site_in_scope(auth, sensor_id))
    return ReviewAssigneeDirectory(items=eligible[:limit], truncated=len(eligible) > limit)
