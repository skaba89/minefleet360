"""Pure replay classification; persistence must enforce uniqueness transactionally."""

from typing import Literal

from app.iot.measurement_ingestion import PreparedMeasurement

ReplayDecision = Literal["NEW", "REPLAY", "CONFLICT"]


def classify_replay(
    incoming: PreparedMeasurement, existing: PreparedMeasurement | None
) -> ReplayDecision:
    """Compare only events with the same server-resolved identity."""
    if existing is None:
        return "NEW"
    if (
        incoming.tenant_id != existing.tenant_id
        or incoming.sensor_id != existing.sensor_id
        or incoming.external_event_id != existing.external_event_id
    ):
        raise ValueError("existing measurement identity does not match")
    return "REPLAY" if incoming.digest == existing.digest else "CONFLICT"
