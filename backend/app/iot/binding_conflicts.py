"""Read-only preflight; not a concurrency-safe write constraint."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.iot.binding_window import BindingWindow


def has_binding_conflict(
    db: Session,
    *,
    tenant_id: UUID,
    sensor_id: UUID,
    vehicle_id: UUID,
    position_code: str,
    start: datetime,
    end: datetime | None,
    tyre_id: UUID | None = None,
) -> bool:
    BindingWindow(start, end)
    return bool(
        db.scalar(
            text(
                "SELECT EXISTS (SELECT 1 FROM iot_wheel_binding "
                "WHERE tenant_id = :tenant AND "
                "(sensor_id = :sensor OR (vehicle_id = :vehicle AND position_code = :position) "
                "OR tyre_id = CAST(:tyre AS uuid)) "
                "AND (valid_to IS NULL OR valid_to > :start) "
                "AND (CAST(:end AS timestamptz) IS NULL OR valid_from < CAST(:end AS timestamptz)))"
            ),
            {
                "tenant": tenant_id,
                "sensor": sensor_id,
                "vehicle": vehicle_id,
                "position": position_code,
                "tyre": tyre_id,
                "start": start,
                "end": end,
            },
        )
    )
