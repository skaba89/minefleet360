"""Read-only wheel history, scoped by the caller's authorized tenant and sites.

Returns internal ORM rows; callers must project only authorized public fields.
This is an internal query contract, not an exposed HTTP endpoint.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iot.models import IoTWheelMeasurement


def read_wheel_history(
    db: Session,
    *,
    tenant_id: UUID,
    site_ids: tuple[UUID, ...],
    sensor_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 100,
) -> list[IoTWheelMeasurement]:
    if start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("history range must include timezones")
    if start.astimezone(UTC) >= end.astimezone(UTC) or not 1 <= limit <= 500:
        raise ValueError("invalid history range or limit")
    if not site_ids:
        return []
    query = (
        select(IoTWheelMeasurement)
        .where(
            IoTWheelMeasurement.tenant_id == tenant_id,
            IoTWheelMeasurement.site_id.in_(site_ids),
            IoTWheelMeasurement.sensor_id == sensor_id,
            IoTWheelMeasurement.measured_at >= start,
            IoTWheelMeasurement.measured_at < end,
        )
        .order_by(IoTWheelMeasurement.measured_at.desc(), IoTWheelMeasurement.measurement_id.desc())
        .limit(limit)
    )
    return list(db.scalars(query))
