"""Review candidates only; not a certified alarm or a vehicle control."""

from dataclasses import dataclass
from math import isfinite

from app.iot.wheel_signal_quality import SignalQuality


@dataclass(frozen=True)
class ReviewLimits:
    minimum_pressure_kpa: float
    maximum_pressure_kpa: float
    maximum_temperature_c: float

    def __post_init__(self) -> None:
        values = (self.minimum_pressure_kpa, self.maximum_pressure_kpa, self.maximum_temperature_c)
        if not all(isfinite(value) for value in values):
            raise ValueError("non-finite review limits")
        if not 0 <= self.minimum_pressure_kpa < self.maximum_pressure_kpa <= 3000:
            raise ValueError("invalid pressure limits")
        if not -80 <= self.maximum_temperature_c <= 350:
            raise ValueError("invalid temperature limit")


def review_candidates(
    limits: ReviewLimits,
    quality: SignalQuality,
    *,
    pressure_kpa: float | None,
    temperature_c: float | None,
    wheel_loose: bool | None,
) -> tuple[str, ...]:
    if quality != "RECENT":
        return ("SIGNAL_REVIEW",)
    result: list[str] = []
    if pressure_kpa is not None:
        if not isfinite(pressure_kpa) or not 0 <= pressure_kpa <= 3000:
            result.append("INVALID_PRESSURE")
        elif pressure_kpa < limits.minimum_pressure_kpa:
            result.append("LOW_PRESSURE")
        elif pressure_kpa > limits.maximum_pressure_kpa:
            result.append("HIGH_PRESSURE")
    if temperature_c is not None:
        if not isfinite(temperature_c) or not -80 <= temperature_c <= 350:
            result.append("INVALID_TEMPERATURE")
        elif temperature_c > limits.maximum_temperature_c:
            result.append("HIGH_TEMPERATURE")
    if wheel_loose is True:
        result.append("LOOSENING_REVIEW")
    return tuple(result)
