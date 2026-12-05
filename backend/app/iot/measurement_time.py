"""Timestamp validation for future authenticated wheel ingestion."""

from datetime import UTC, datetime, timedelta

from app.iot.measurements import WheelMeasurement


def validate_measurement_time(
    measurement: WheelMeasurement,
    received_at: datetime,
    *,
    future_tolerance: timedelta,
    maximum_age: timedelta,
) -> None:
    """Reject future or stale events using explicitly configured tolerances."""
    if received_at.utcoffset() is None:
        raise ValueError("received_at must include a timezone")
    if future_tolerance < timedelta(0) or maximum_age <= timedelta(0):
        raise ValueError("invalid measurement time policy")
    age = received_at.astimezone(UTC) - measurement.measured_at.astimezone(UTC)
    if age < -future_tolerance:
        raise ValueError("measurement is too far in the future")
    if age > maximum_age:
        raise ValueError("measurement is too old")
