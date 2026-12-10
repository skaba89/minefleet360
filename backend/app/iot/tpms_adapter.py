"""Generic TPMS adapter; no public endpoint or vendor certification."""

from datetime import datetime

from app.iot.measurements import WheelMeasurement
from app.iot.pressure_units import PressureUnit, normalize_pressure


def adapt_tpms(
    *,
    external_event_id: str,
    measured_at: datetime,
    pressure: float,
    unit: PressureUnit,
    temperature_c: float | None = None,
) -> WheelMeasurement:
    return WheelMeasurement(
        external_event_id=external_event_id,
        measured_at=measured_at,
        pressure_kpa=normalize_pressure(pressure, unit),
        temperature_c=temperature_c,
        sensor_kind="TPMS",
    )
