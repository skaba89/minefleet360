from datetime import UTC, datetime, timedelta, timezone

from app.iot.measurement_identity import measurement_digest
from app.iot.measurements import WheelMeasurement


def test_equivalent_instants_have_same_digest() -> None:
    utc = datetime(2026, 12, 4, 12, tzinfo=UTC)
    first = WheelMeasurement(external_event_id="evt-1", measured_at=utc, sensor_kind="TPMS", pressure_kpa=800)
    second = first.model_copy(update={"measured_at": utc.astimezone(timezone(timedelta(hours=1)))})
    assert measurement_digest(first) == measurement_digest(second)


def test_different_measurement_changes_digest() -> None:
    first = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=datetime(2026, 12, 4, tzinfo=UTC),
        sensor_kind="TPMS",
        pressure_kpa=800,
    )
    second = first.model_copy(update={"pressure_kpa": 810.0})
    assert measurement_digest(first) != measurement_digest(second)
