import pytest

from app.iot.pressure_units import normalize_pressure


def test_pressure_units() -> None:
    assert normalize_pressure(8, "bar") == 800
    assert normalize_pressure(800, "kPa") == 800
    assert normalize_pressure(100, "psi") == pytest.approx(689.4757293168)


def test_invalid_pressure_values() -> None:
    for value in (-1, float("nan"), float("inf"), 3001):
        with pytest.raises(ValueError):
            normalize_pressure(value, "kPa")
    with pytest.raises(ValueError):
        normalize_pressure(31, "bar")
