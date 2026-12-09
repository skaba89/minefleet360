"""Allowlisted observation export contract; no warehouse deployment."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.iot.models import IoTWheelMeasurement


class WarehouseObservation(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    measurement_id: UUID
    site_id: UUID
    sensor_id: UUID
    measured_at: datetime
    received_at: datetime
    pressure_kpa: float | None
    temperature_c: float | None


def project_physical_observations(
    rows: list[IoTWheelMeasurement],
) -> list[WarehouseObservation]:
    return [
        WarehouseObservation.model_validate(row)
        for row in rows
        if row.source_kind == "PHYSICAL"
    ]
