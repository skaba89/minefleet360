"""Pure data-readiness guard; no prediction or model inference."""

from datetime import datetime
from math import isfinite


def eligible_physical_observation(
    *,
    source_kind: str,
    measured_at: datetime,
    received_at: datetime,
    cutoff: datetime,
    pressure_kpa: float | None,
    temperature_c: float | None,
) -> bool:
    if source_kind != "PHYSICAL":
        return False
    if any(value.utcoffset() is None for value in (measured_at, received_at, cutoff)):
        return False
    if not measured_at <= received_at <= cutoff:
        return False
    if pressure_kpa is None and temperature_c is None:
        return False
    if pressure_kpa is not None and (not isfinite(pressure_kpa) or not 0 <= pressure_kpa <= 3000):
        return False
    return not (
        temperature_c is not None and (not isfinite(temperature_c) or not -80 <= temperature_c <= 350)
    )
