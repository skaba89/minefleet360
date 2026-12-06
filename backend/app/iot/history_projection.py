"""Explicit public-safe projection of internal wheel history rows."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.iot.models import IoTWheelMeasurement
from app.iot.schemas import SensorKind, SourceKind


class WheelHistoryPoint(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    measurement_id: UUID
    sensor_id: UUID
    measured_at: datetime
    received_at: datetime
    sensor_kind: SensorKind
    source_kind: SourceKind
    pressure_kpa: float | None
    temperature_c: float | None
    wheel_loose: bool | None


def project_wheel_history(rows: list[IoTWheelMeasurement]) -> list[WheelHistoryPoint]:
    return [WheelHistoryPoint.model_validate(row) for row in rows]
