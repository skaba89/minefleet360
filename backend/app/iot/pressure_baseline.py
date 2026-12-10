"""Descriptive per-sensor pressure baseline, not a safety threshold or prediction."""

from dataclasses import dataclass
from math import isfinite
from statistics import median


@dataclass(frozen=True)
class PressureBaseline:
    count: int
    median_kpa: float
    mad_kpa: float


def pressure_baseline(values: list[float], *, minimum_samples: int) -> PressureBaseline | None:
    if minimum_samples < 3:
        raise ValueError("minimum sample size must be at least three")
    valid = [value for value in values if isfinite(value) and 0 <= value <= 3000]
    if len(valid) < minimum_samples:
        return None
    center = float(median(valid))
    dispersion = float(median([abs(value - center) for value in valid]))
    return PressureBaseline(len(valid), center, dispersion)
