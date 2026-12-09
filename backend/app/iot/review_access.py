"""Internal authorized read contract for the future review center."""

from datetime import datetime
from uuid import UUID

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.iot.review_projection import WheelReviewEvent, project_review_events
from app.iot.review_read import read_review_events
from app.organization.contracts import active_site_in_scope


def authorized_review_history(
    auth: Authorized, *, site_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[WheelReviewEvent]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    site = active_site_in_scope(auth.db, auth.scope, site_id)
    if site is None or site.tenant_id != auth.tenant_id:
        raise AppError("NOT_FOUND")
    return project_review_events(read_review_events(auth, site_id=site_id, start=start, end=end, limit=limit))
