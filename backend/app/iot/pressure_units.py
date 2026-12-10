"""Normalize explicit pressure units; no vendor or hardware qualification."""

from math import isfinite
from typing import Literal

PressureUnit = Literal["kPa", "bar", "psi"]
_FACTORS: dict[PressureUnit, float] = {"kPa": 1.0, "bar": 100.0, "psi": 6.894757293168}


def normalize_pressure(value: float, unit: PressureUnit) -> float:
    if unit not in _FACTORS or not isfinite(value):
        raise ValueError("invalid pressure or unit")
    result = value * _FACTORS[unit]
    if not 0 <= result <= 3000:
        raise ValueError("pressure outside supported range")
    return result
