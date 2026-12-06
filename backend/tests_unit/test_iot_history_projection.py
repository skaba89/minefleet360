from datetime import UTC, datetime
from uuid import uuid4

from app.iot.history_projection import project_wheel_history
from app.iot.models import IoTWheelMeasurement


def test_history_projection_excludes_internal_fields() -> None:
    now = datetime.now(UTC)
    row = IoTWheelMeasurement(
        measurement_id=uuid4(),
        tenant_id=uuid4(),
        site_id=uuid4(),
        sensor_id=uuid4(),
        source_kind="PHYSICAL",
        sensor_kind="TPMS",
        external_event_id="test-event",
        digest="a" * 64,
        measured_at=now,
        received_at=now,
        pressure_kpa=800,
    )
    result = project_wheel_history([row])[0].model_dump()
    assert result["pressure_kpa"] == 800
    assert result["source_kind"] == "PHYSICAL"
    assert result["temperature_c"] is None
    assert {"tenant_id", "site_id", "digest", "external_event_id"}.isdisjoint(result)
    assert project_wheel_history([]) == []
