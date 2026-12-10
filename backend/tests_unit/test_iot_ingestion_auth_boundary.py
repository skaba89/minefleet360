from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch
from uuid import uuid4

from app.iot.wheel_ingestion_service import ingest_wheel_event


def test_rejected_gateway_never_reads_sensor_or_writes() -> None:
    db = Mock()
    with patch("app.iot.wheel_ingestion_service.authenticate_gateway", return_value=None):
        result = ingest_wheel_event(
            db,
            tenant_id=uuid4(),
            credential_id=uuid4(),
            secret="invalid-test-credential",
            sensor_id=uuid4(),
            measurement=Mock(),
            received_at=datetime(2026, 12, 10, tzinfo=UTC),
            future_tolerance=timedelta(seconds=5),
            maximum_age=timedelta(minutes=5),
        )
    assert result is None
    assert not db.mock_calls
