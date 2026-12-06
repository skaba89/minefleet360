from datetime import UTC, datetime
from uuid import uuid4

from app.iot.history_projection import project_wheel_history
from app.iot.models import IoTWheelMeasurement


def test_public_history_contract_is_an_exact_allowlist() -> None:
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
        pressure_kpa=0,
        temperature_c=0,
        wheel_loose=False,
    )
    result = project_wheel_history([row])[0].model_dump(mode="json")
    assert set(result) == {
        "measurement_id",
        "sensor_id",
        "measured_at",
        "received_at",
        "sensor_kind",
        "source_kind",
        "pressure_kpa",
        "temperature_c",
        "wheel_loose",
    }
    assert result["pressure_kpa"] == 0
    assert result["temperature_c"] == 0
    assert result["wheel_loose"] is False
    assert result["sensor_id"] == str(row.sensor_id)
