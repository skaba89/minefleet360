"""Prepare an authenticated wheel event for future transactional persistence.

The caller supplies server-resolved sensor metadata, never client-supplied scope.
This module does not authenticate devices, authorize writes or persist data.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.iot.measurement_identity import measurement_digest
from app.iot.measurement_time import validate_measurement_time
from app.iot.measurements import WheelMeasurement


@dataclass(frozen=True)
class PreparedMeasurement:
    tenant_id: UUID
    sensor_id: UUID
    external_event_id: str
    measured_at: datetime
    received_at: datetime
    digest: str
    pressure_kpa: float | None = None
    temperature_c: float | None = None
    wheel_loose: bool | None = None
    sensor_kind: str | None = None


def prepare_measurement(
    measurement: WheelMeasurement,
    *,
    tenant_id: UUID,
    sensor_id: UUID,
    registered_sensor_kind: str,
    received_at: datetime,
    future_tolerance: timedelta,
    maximum_age: timedelta,
) -> PreparedMeasurement:
    """Bind validated event identity to the server-resolved sensor."""
    if measurement.sensor_kind != registered_sensor_kind:
        raise ValueError("measurement sensor kind does not match registered sensor")
    validate_measurement_time(
        measurement, received_at, future_tolerance=future_tolerance, maximum_age=maximum_age
    )
    return PreparedMeasurement(
        tenant_id=tenant_id,
        sensor_id=sensor_id,
        external_event_id=measurement.external_event_id,
        measured_at=measurement.measured_at.astimezone(UTC),
        received_at=received_at.astimezone(UTC),
        digest=measurement_digest(measurement),
        pressure_kpa=measurement.pressure_kpa,
        temperature_c=measurement.temperature_c,
        wheel_loose=measurement.wheel_loose,
        sensor_kind=registered_sensor_kind,
    )
