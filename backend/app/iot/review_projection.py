"""Explicit projection for a future read-only human review interface."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.iot.schemas import SourceKind


class WheelReviewEvent(BaseModel):
    measurement_id: UUID
    site_id: UUID
    sensor_id: UUID
    source_kind: SourceKind
    measured_at: datetime
    evaluated_at: datetime
    review_code: Literal[
        "SIGNAL_REVIEW",
        "INVALID_PRESSURE",
        "LOW_PRESSURE",
        "HIGH_PRESSURE",
        "INVALID_TEMPERATURE",
        "HIGH_TEMPERATURE",
        "LOOSENING_REVIEW",
    ]


def project_review_events(rows: list[dict[str, object]]) -> list[WheelReviewEvent]:
    return [WheelReviewEvent.model_validate(row) for row in rows]
