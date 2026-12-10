"""Descriptive analysis with strict temporal and sensor isolation."""

from app.iot.models import IoTWheelMeasurement
from app.iot.predictive_quality import eligible_physical_observation
from app.iot.pressure_baseline import pressure_baseline
from app.iot.pressure_deviation import PressureDeviation, describe_pressure_deviation


def sensor_deviation(
    current: IoTWheelMeasurement, history: list[IoTWheelMeasurement], *, minimum_samples: int
) -> PressureDeviation | None:
    if current.pressure_kpa is None or not eligible_physical_observation(
        source_kind=current.source_kind,
        measured_at=current.measured_at,
        received_at=current.received_at,
        cutoff=current.received_at,
        pressure_kpa=current.pressure_kpa,
        temperature_c=current.temperature_c,
    ):
        return None
    samples: list[float] = []
    seen = set()
    for row in history:
        if (
            row.tenant_id != current.tenant_id
            or row.site_id != current.site_id
            or row.sensor_id != current.sensor_id
            or row.measurement_id in seen
            or row.measured_at.utcoffset() is None
            or row.received_at.utcoffset() is None
            or row.received_at > current.measured_at
            or row.measured_at >= current.measured_at
            or row.pressure_kpa is None
        ):
            continue
        if eligible_physical_observation(
            source_kind=row.source_kind,
            measured_at=row.measured_at,
            received_at=row.received_at,
            cutoff=current.received_at,
            pressure_kpa=row.pressure_kpa,
            temperature_c=row.temperature_c,
        ):
            seen.add(row.measurement_id)
            samples.append(row.pressure_kpa)
    return describe_pressure_deviation(
        current.pressure_kpa, pressure_baseline(samples, minimum_samples=minimum_samples)
    )
