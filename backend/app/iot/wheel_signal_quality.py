"""Deterministic telemetry quality assessment, not a predictive safety alarm."""

from datetime import UTC, datetime, timedelta
from typing import Literal

SignalQuality = Literal["MISSING", "INVALID", "STALE", "RECENT"]


def classify_signal(
    measured_at: datetime | None,
    received_at: datetime | None,
    *,
    now: datetime,
    maximum_age: timedelta,
    future_tolerance: timedelta,
) -> SignalQuality:
    if maximum_age <= timedelta(0) or future_tolerance < timedelta(0):
        raise ValueError("invalid signal policy")
    if measured_at is None or received_at is None:
        return "MISSING"
    if any(value.utcoffset() is None for value in (measured_at, received_at, now)):
        return "INVALID"
    measured = measured_at.astimezone(UTC)
    received = received_at.astimezone(UTC)
    current = now.astimezone(UTC)
    if (
        measured > current + future_tolerance
        or received > current + future_tolerance
        or measured > received + future_tolerance
    ):
        return "INVALID"
    if current - measured > maximum_age or current - received > maximum_age:
        return "STALE"
    return "RECENT"
