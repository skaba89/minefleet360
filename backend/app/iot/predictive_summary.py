"""Describe a bounded observation sample; not an inference model."""

from dataclasses import dataclass

from app.iot.models import IoTWheelMeasurement


@dataclass(frozen=True)
class ObservationSummary:
    observations: int
    sensors: int
    pressure_observations: int
    temperature_observations: int


def summarize_physical_sample(rows: list[IoTWheelMeasurement]) -> ObservationSummary:
    physical = [row for row in rows if row.source_kind == "PHYSICAL"]
    return ObservationSummary(
        observations=len(physical),
        sensors=len({row.sensor_id for row in physical}),
        pressure_observations=sum(row.pressure_kpa is not None for row in physical),
        temperature_observations=sum(row.temperature_c is not None for row in physical),
    )
