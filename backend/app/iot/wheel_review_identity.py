"""Stable review candidate identity; persistence and acknowledgement are separate."""

from hashlib import sha256
from uuid import UUID

REVIEW_CODES = frozenset(
    {
        "SIGNAL_REVIEW",
        "INVALID_PRESSURE",
        "LOW_PRESSURE",
        "HIGH_PRESSURE",
        "INVALID_TEMPERATURE",
        "HIGH_TEMPERATURE",
        "LOOSENING_REVIEW",
    }
)


def review_event_identity(tenant_id: UUID, measurement_id: UUID, code: str) -> str:
    if code not in REVIEW_CODES:
        raise ValueError("unknown review code")
    return sha256(f"wheel-review:v1:{tenant_id}:{measurement_id}:{code}".encode()).hexdigest()
