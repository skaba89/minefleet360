import pytest

from app.iot.pressure_baseline import PressureBaseline, pressure_baseline


def test_baseline_resists_single_extreme_observation() -> None:
    assert pressure_baseline([790, 800, 810, 800, 3000], minimum_samples=5) == PressureBaseline(
        5, 800, 10
    )


def test_invalid_samples_do_not_count_toward_minimum() -> None:
    assert pressure_baseline([800, 810, float("nan"), -1, 3001], minimum_samples=3) is None
    assert pressure_baseline([800, 800, 800], minimum_samples=3) == PressureBaseline(3, 800, 0)
    with pytest.raises(ValueError, match="minimum sample"):
        pressure_baseline([800], minimum_samples=1)
