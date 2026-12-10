from uuid import uuid4

from app.iot.models import IoTWheelMeasurement
from app.iot.predictive_summary import ObservationSummary, summarize_physical_sample


def test_summary_excludes_simulated_observations() -> None:
    sensor = uuid4()
    rows = [
        IoTWheelMeasurement(source_kind="PHYSICAL", sensor_id=sensor, pressure_kpa=800),
        IoTWheelMeasurement(source_kind="PHYSICAL", sensor_id=sensor, temperature_c=25),
        IoTWheelMeasurement(source_kind="SIMULATED", sensor_id=uuid4(), pressure_kpa=900),
    ]
    assert summarize_physical_sample(rows) == ObservationSummary(2, 1, 1, 1)
    assert summarize_physical_sample([]) == ObservationSummary(0, 0, 0, 0)
