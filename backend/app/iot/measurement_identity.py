"""Canonical measurement identity for future transactional ingestion."""

import hashlib
import json
from datetime import UTC

from app.iot.measurements import WheelMeasurement


def measurement_digest(measurement: WheelMeasurement) -> str:
    """Hash normalized content, not transport metadata or tenant identity.

    The caller must scope the idempotency key to the authenticated tenant and sensor.
    This digest alone does not enforce uniqueness or authenticate a device.
    """
    payload = measurement.model_dump(mode="json")
    payload["measured_at"] = measurement.measured_at.astimezone(UTC).isoformat()
    for field in ("pressure_kpa", "temperature_c"):
        if payload[field] == 0:
            payload[field] = 0.0
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
