"""Transport-neutral TPMS request; no public endpoint or credential routing."""

from datetime import datetime
from typing import Annotated

from pydantic import Field

from app.core.http import StrictModel
from app.iot.measurements import WheelMeasurement
from app.iot.pressure_units import PressureUnit
from app.iot.tpms_adapter import adapt_tpms


class TpmsRequest(StrictModel):
    external_event_id: Annotated[str, Field(min_length=1, max_length=120)]
    measured_at: datetime
    pressure: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    unit: PressureUnit
    temperature_c: Annotated[float, Field(ge=-80, le=350, allow_inf_nan=False)] | None = None

    def to_measurement(self) -> WheelMeasurement:
        return adapt_tpms(
            external_event_id=self.external_event_id,
            measured_at=self.measured_at,
            pressure=self.pressure,
            unit=self.unit,
            temperature_c=self.temperature_c,
        )
