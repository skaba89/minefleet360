from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.iot.measurements import WheelMeasurement


def test_tpms_accepts_normalized_values() -> None:
    result = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=datetime.now(UTC),
        sensor_kind="TPMS",
        pressure_kpa=800,
        temperature_c=50,
    )
    assert result.pressure_kpa == 800


def test_naive_timestamp_refused() -> None:
    with pytest.raises(ValidationError):
        WheelMeasurement(
            external_event_id="evt-1",
            measured_at=datetime(2026, 12, 4),
            sensor_kind="TPMS",
            pressure_kpa=800,
        )


def test_wrong_sensor_measurement_refused() -> None:
    with pytest.raises(ValidationError):
        WheelMeasurement(
            external_event_id="evt-1",
            measured_at=datetime.now(UTC),
            sensor_kind="HUB_TEMPERATURE",
            pressure_kpa=800,
        )


def test_non_finite_pressure_refused() -> None:
    with pytest.raises(ValidationError):
        WheelMeasurement(
            external_event_id="evt-1",
            measured_at=datetime.now(UTC),
            sensor_kind="TPMS",
            pressure_kpa=float("nan"),
        )


def test_false_is_valid_measured_looseness() -> None:
    result = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=datetime.now(UTC),
        sensor_kind="WHEEL_LOOSENING",
        wheel_loose=False,
    )
    assert result.wheel_loose is False
