import pytest

from app.iot.wheel_review_rules import ReviewLimits, review_candidates

LIMITS = ReviewLimits(700, 900, 80)


def test_review_limits_and_signal_quality() -> None:
    assert review_candidates(
        LIMITS, "RECENT", pressure_kpa=700, temperature_c=80, wheel_loose=False
    ) == ()
    assert review_candidates(
        LIMITS, "RECENT", pressure_kpa=900, temperature_c=None, wheel_loose=None
    ) == ()
    assert review_candidates(
        LIMITS, "RECENT", pressure_kpa=699, temperature_c=81, wheel_loose=True
    ) == ("LOW_PRESSURE", "HIGH_TEMPERATURE", "LOOSENING_REVIEW")
    assert review_candidates(
        LIMITS, "RECENT", pressure_kpa=901, temperature_c=None, wheel_loose=None
    ) == ("HIGH_PRESSURE",)
    assert review_candidates(
        LIMITS, "STALE", pressure_kpa=699, temperature_c=81, wheel_loose=True
    ) == ("SIGNAL_REVIEW",)
    assert review_candidates(
        LIMITS, "RECENT", pressure_kpa=float("nan"), temperature_c=float("inf"), wheel_loose=None
    ) == ("INVALID_PRESSURE", "INVALID_TEMPERATURE")


@pytest.mark.parametrize("values", [(900, 700, 80), (700, 900, 351), (float("nan"), 900, 80)])
def test_invalid_limits(values: tuple[float, float, float]) -> None:
    with pytest.raises(ValueError):
        ReviewLimits(*values)
