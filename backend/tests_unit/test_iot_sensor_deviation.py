from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.iot.models import IoTWheelMeasurement
from app.iot.pressure_deviation import PressureDeviation
from app.iot.sensor_deviation import sensor_deviation


def test_sensor_baseline_excludes_unrelated_and_future_samples() -> None:
    tenant, site, sensor = uuid4(), uuid4(), uuid4()
    now = datetime(2026, 12, 10, tzinfo=UTC)

    def row(value: float, minutes: int) -> IoTWheelMeasurement:
        instant = now + timedelta(minutes=minutes)
        return IoTWheelMeasurement(
            tenant_id=tenant,
            site_id=site,
            sensor_id=sensor,
            measurement_id=uuid4(),
            source_kind="PHYSICAL",
            measured_at=instant,
            received_at=instant,
            pressure_kpa=value,
        )

    current = row(740, 0)
    history = [row(780, -3), row(800, -2), row(820, -1)]
    foreign = row(2000, -4)
    foreign.tenant_id = uuid4()
    simulated = row(2000, -5)
    simulated.source_kind = "SIMULATED"
    delayed = row(2000, -6)
    delayed.received_at = now + timedelta(seconds=1)
    naive = row(2000, -7)
    naive.measured_at = naive.measured_at.replace(tzinfo=None)
    other_sensor = row(2000, -8)
    other_sensor.sensor_id = uuid4()
    history.extend([foreign, simulated, row(2000, 1), history[0], delayed, naive, other_sensor])
    assert sensor_deviation(current, history, minimum_samples=3) == PressureDeviation(-60, 3)
    assert sensor_deviation(current, history, minimum_samples=4) is None
