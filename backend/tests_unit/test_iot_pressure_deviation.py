from app.iot.pressure_baseline import PressureBaseline
from app.iot.pressure_deviation import PressureDeviation, describe_pressure_deviation


def test_descriptive_deviation() -> None:
    baseline = PressureBaseline(10, 800, 20)
    assert describe_pressure_deviation(740, baseline) == PressureDeviation(-60, 3)


def test_missing_invalid_or_constant_baseline() -> None:
    assert describe_pressure_deviation(800, None) is None
    assert describe_pressure_deviation(float("nan"), PressureBaseline(10, 800, 20)) is None
    assert describe_pressure_deviation(750, PressureBaseline(10, 800, 0)) == PressureDeviation(-50, None)
    assert describe_pressure_deviation(750, PressureBaseline(2, 800, 20)) is None
