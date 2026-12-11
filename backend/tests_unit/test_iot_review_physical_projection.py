from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.iot.review_projection import WheelReviewEvent


def test_review_projection_requires_physical_source() -> None:
    now = datetime(2026, 12, 11, tzinfo=UTC)
    row = {
        "measurement_id": uuid4(),
        "site_id": uuid4(),
        "sensor_id": uuid4(),
        "measured_at": now,
        "evaluated_at": now,
        "review_code": "LOW_PRESSURE",
        "source_kind": "PHYSICAL",
    }
    assert WheelReviewEvent.model_validate(row).source_kind == "PHYSICAL"
    row["source_kind"] = "SIMULATED"
    with pytest.raises(ValidationError):
        WheelReviewEvent.model_validate(row)
