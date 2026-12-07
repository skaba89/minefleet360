"""Authorization boundary for wheel history; no HTTP exposure yet."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.iot.history_projection import WheelHistoryPoint, project_wheel_history
from app.iot.measurement_read import read_wheel_history
from app.iot.models import IoTSensor


def authorized_wheel_history(
    auth: Authorized,
    *,
    sensor_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 100,
) -> list[WheelHistoryPoint]:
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
    if start.utcoffset() is None or end.utcoffset() is None:
        raise AppError("VALIDATION_ERROR")
    if end.astimezone(UTC) - start.astimezone(UTC) > timedelta(days=31):
        raise AppError("VALIDATION_ERROR")
    try:
        rows = read_wheel_history(
            auth.db,
            tenant_id=auth.tenant_id,
            site_ids=(site_id,),
            sensor_id=sensor_id,
            start=start,
            end=end,
            limit=limit,
        )
    except ValueError as exc:
        raise AppError("VALIDATION_ERROR") from exc
    return project_wheel_history(rows)
