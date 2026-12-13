"""Pure validation of wheel telemetry before any ingestion or persistence.

No device activation, database writes, or alarm thresholds are implied.
Vendor adapters must normalize units before using this contract.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.core.http import StrictModel

# strict=True : une chaîne ou un booléen n'est jamais converti en valeur mesurée (P04-C).
Pressure = Annotated[float, Field(ge=0, le=3000, allow_inf_nan=False, strict=True)]
Temperature = Annotated[float, Field(ge=-80, le=350, allow_inf_nan=False, strict=True)]
Loosening = Annotated[bool, Field(strict=True)]


class WheelMeasurement(StrictModel):
    external_event_id: Annotated[str, Field(min_length=1, max_length=120)]
    measured_at: datetime
    pressure_kpa: Pressure | None = None
    temperature_c: Temperature | None = None
    wheel_loose: Loosening | None = None
    sensor_kind: Literal["TPMS", "HUB_TEMPERATURE", "WHEEL_LOOSENING", "COMBINED"]

    @field_validator("measured_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.utcoffset() is None:
            raise ValueError("measured_at must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_measurements(self) -> "WheelMeasurement":
        pressure = self.pressure_kpa is not None
        temperature = self.temperature_c is not None
        loose = self.wheel_loose is not None
        if not (pressure or temperature or loose):
            raise ValueError("at least one measured value is required")
        if self.sensor_kind == "TPMS" and (not pressure or loose):
            raise ValueError("TPMS requires pressure and does not report wheel loosening")
        if self.sensor_kind == "HUB_TEMPERATURE" and (not temperature or pressure or loose):
            raise ValueError("hub sensor requires temperature only")
        if self.sensor_kind == "WHEEL_LOOSENING" and (not loose or pressure or temperature):
            raise ValueError("loosening sensor requires wheel_loose only")
        return self
