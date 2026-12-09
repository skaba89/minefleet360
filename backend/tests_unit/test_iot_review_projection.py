from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.iot.review_projection import project_review_events


def test_review_projection_does_not_expose_internal_fields() -> None:
    now = datetime(2026, 12, 9, tzinfo=UTC)
    row = {
        "measurement_id": uuid4(),
        "site_id": uuid4(),
        "sensor_id": uuid4(),
        "source_kind": "PHYSICAL",
        "measured_at": now,
        "evaluated_at": now,
        "review_code": "LOW_PRESSURE",
        "digest": "internal",
        "tenant_id": uuid4(),
    }
    result = project_review_events([row])[0].model_dump()
    assert result["review_code"] == "LOW_PRESSURE"
    assert "digest" not in result
    assert "tenant_id" not in result
    with pytest.raises(ValidationError):
        project_review_events([{**row, "review_code": "UNKNOWN"}])
