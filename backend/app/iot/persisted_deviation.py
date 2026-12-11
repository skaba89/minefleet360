"""Internal descriptive analysis over bounded persisted observations."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iot.models import IoTWheelMeasurement
from app.iot.pressure_deviation import PressureDeviation
from app.iot.sensor_deviation import sensor_deviation


def persisted_sensor_deviation(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    measurement_id: UUID,
    start: datetime,
    minimum_samples: int,
    limit: int = 500,
) -> PressureDeviation | None:
    if start.utcoffset() is None or not 3 <= minimum_samples <= limit <= 1000:
        raise ValueError("invalid historical extraction parameters")
    current = db.scalar(
        select(IoTWheelMeasurement).where(
            IoTWheelMeasurement.tenant_id == tenant_id,
            IoTWheelMeasurement.site_id == site_id,
            IoTWheelMeasurement.measurement_id == measurement_id,
            IoTWheelMeasurement.source_kind == "PHYSICAL",
        )
    )
    if current is None or current.measured_at <= start:
        return None
    history = list(
        db.scalars(
            select(IoTWheelMeasurement)
            .where(
                IoTWheelMeasurement.tenant_id == tenant_id,
                IoTWheelMeasurement.site_id == site_id,
                IoTWheelMeasurement.sensor_id == current.sensor_id,
                IoTWheelMeasurement.source_kind == "PHYSICAL",
                IoTWheelMeasurement.measured_at >= start,
                IoTWheelMeasurement.measured_at < current.measured_at,
                IoTWheelMeasurement.received_at <= current.measured_at,
                IoTWheelMeasurement.measured_at <= IoTWheelMeasurement.received_at,
                IoTWheelMeasurement.pressure_kpa.is_not(None),
            )
            .order_by(IoTWheelMeasurement.measured_at.desc(), IoTWheelMeasurement.measurement_id)
            .limit(limit)
        )
    )
    return sensor_deviation(current, history, minimum_samples=minimum_samples)
