"""Internal authorized read contract for the future review center."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.iot.models import IoTSensor
from app.iot.review_projection import WheelReviewEvent, project_review_events
from app.iot.review_read import read_review_events
from app.organization.contracts import site_in_scope


def authorized_review_history(
    auth: Authorized, *, site_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[WheelReviewEvent]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    site = site_in_scope(auth.db, auth.scope, site_id)
    if site is None or site.tenant_id != auth.tenant_id:
        raise AppError("NOT_FOUND")
    return project_review_events(read_review_events(auth, site_id=site_id, start=start, end=end, limit=limit))


def authorized_sensor_reviews(
    auth: Authorized, *, sensor_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[WheelReviewEvent]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    query = select(IoTSensor.site_id).where(
        IoTSensor.tenant_id == auth.tenant_id,
        IoTSensor.sensor_id == sensor_id,
    )
    if not auth.scope.tenant_wide:
        query = query.where(IoTSensor.site_id.in_(auth.scope.site_ids))
    site_id = auth.db.scalar(query)
    if site_id is None:
        raise AppError("NOT_FOUND")
    return project_review_events(
        read_review_events(auth, site_id=site_id, sensor_id=sensor_id, start=start, end=end, limit=limit)
    )
