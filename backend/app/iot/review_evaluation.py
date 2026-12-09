"""Evaluate stored measurements for human review, never automatic vehicle control."""

from datetime import datetime, timedelta

from app.iot.models import IoTWheelMeasurement
from app.iot.wheel_review_rules import ReviewLimits, review_candidates
from app.iot.wheel_signal_quality import classify_signal


def evaluate_measurement(
    measurement: IoTWheelMeasurement,
    *,
    limits: ReviewLimits,
    evaluated_at: datetime,
    maximum_age: timedelta,
    future_tolerance: timedelta,
) -> tuple[str, ...]:
    if evaluated_at.utcoffset() is None:
        raise ValueError("evaluation requires timezone")
    if measurement.source_kind != "PHYSICAL":
        return ()
    quality = classify_signal(
        measurement.measured_at,
        measurement.received_at,
        now=evaluated_at,
        maximum_age=maximum_age,
        future_tolerance=future_tolerance,
    )
    return review_candidates(
        limits,
        quality,
        pressure_kpa=measurement.pressure_kpa,
        temperature_c=measurement.temperature_c,
        wheel_loose=measurement.wheel_loose,
    )
