from datetime import UTC, datetime, timedelta

import pytest

from app.iot.measurement_time import validate_measurement_time
from app.iot.measurements import WheelMeasurement

NOW = datetime(2026, 12, 4, tzinfo=UTC)


@pytest.mark.parametrize("seconds", [-3600, 0, 30])
def test_time_policy_accepts_boundaries(seconds: int) -> None:
    measurement = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=NOW + timedelta(seconds=seconds),
        sensor_kind="TPMS",
        pressure_kpa=800,
    )
    validate_measurement_time(
        measurement, NOW, future_tolerance=timedelta(seconds=30), maximum_age=timedelta(hours=1)
    )


@pytest.mark.parametrize("seconds", [-3601, 31])
def test_time_policy_rejects_outside_boundaries(seconds: int) -> None:
    measurement = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=NOW + timedelta(seconds=seconds),
        sensor_kind="TPMS",
        pressure_kpa=800,
    )
    with pytest.raises(ValueError):
        validate_measurement_time(
            measurement, NOW, future_tolerance=timedelta(seconds=30), maximum_age=timedelta(hours=1)
        )
