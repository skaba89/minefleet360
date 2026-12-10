"""Descriptive deviation from a historical baseline, not a safety alarm."""

from dataclasses import dataclass
from math import isfinite

from app.iot.pressure_baseline import PressureBaseline


@dataclass(frozen=True)
class PressureDeviation:
    delta_kpa: float
    absolute_mad_multiple: float | None


def describe_pressure_deviation(
    current_kpa: float, baseline: PressureBaseline | None
) -> PressureDeviation | None:
    if baseline is None or not isfinite(current_kpa) or not 0 <= current_kpa <= 3000:
        return None
    if (
        baseline.count < 3
        or not isfinite(baseline.median_kpa)
        or not 0 <= baseline.median_kpa <= 3000
        or not isfinite(baseline.mad_kpa)
        or baseline.mad_kpa < 0
    ):
        return None
    delta = current_kpa - baseline.median_kpa
    multiple = abs(delta) / baseline.mad_kpa if baseline.mad_kpa > 0 else None
    if multiple is not None and not isfinite(multiple):
        multiple = None
    return PressureDeviation(delta, multiple)
