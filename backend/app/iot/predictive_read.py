"""Internal physical-observation extraction; no training or inference."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iot.models import IoTWheelMeasurement
from app.iot.predictive_quality import eligible_physical_observation


def read_physical_observations(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    start: datetime,
    cutoff: datetime,
    limit: int = 500,
) -> list[IoTWheelMeasurement]:
    if start.utcoffset() is None or cutoff.utcoffset() is None or start >= cutoff or not 1 <= limit <= 1000:
        raise ValueError("invalid extraction window")
    query = (
        select(IoTWheelMeasurement)
        .where(
            IoTWheelMeasurement.tenant_id == tenant_id,
            IoTWheelMeasurement.site_id == site_id,
            IoTWheelMeasurement.source_kind == "PHYSICAL",
            IoTWheelMeasurement.measured_at >= start,
            IoTWheelMeasurement.received_at <= cutoff,
            IoTWheelMeasurement.measured_at <= IoTWheelMeasurement.received_at,
        )
        .order_by(IoTWheelMeasurement.measured_at, IoTWheelMeasurement.measurement_id)
        .limit(limit)
    )
    return [
        row
        for row in db.scalars(query)
        if eligible_physical_observation(
            source_kind=row.source_kind,
            measured_at=row.measured_at,
            received_at=row.received_at,
            cutoff=cutoff,
            pressure_kpa=row.pressure_kpa,
            temperature_c=row.temperature_c,
        )
    ]
