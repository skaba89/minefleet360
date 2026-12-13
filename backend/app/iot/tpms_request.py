"""Transport-neutral TPMS request; HTTP transport and credentials live in telemetry_router.

`decode_tpms_payload` borne et décode un corps brut non fiable selon le contrat
interne MineFleet ; ce n'est ni un format constructeur ni une preuve de compatibilité.
"""

import json
from datetime import datetime
from typing import Annotated

from pydantic import Field, ValidationError, model_validator

from app.core.errors import AppError
from app.core.http import StrictModel
from app.fleet.gps_payload_adapters import _reject_constant, _unique_object
from app.iot.measurements import WheelMeasurement
from app.iot.pressure_units import PressureUnit
from app.iot.tpms_adapter import adapt_tpms

# Un événement TPMS unitaire tient largement dans 4 Kio ; la borne est appliquée avant décodage.
MAX_TPMS_PAYLOAD_BYTES = 4 * 1024


class TpmsRequest(StrictModel):
    external_event_id: Annotated[str, Field(min_length=1, max_length=120)]
    measured_at: datetime
    pressure: Annotated[float, Field(ge=0, allow_inf_nan=False, strict=True)]
    unit: PressureUnit
    temperature_c: Annotated[float, Field(ge=-80, le=350, allow_inf_nan=False, strict=True)] | None = None

    @model_validator(mode="after")
    def validate_canonical_measurement(self) -> "TpmsRequest":
        # Fuseau obligatoire et plage canonique après conversion : refus en validation (422),
        # jamais une exception tardive après authentification.
        self.to_measurement()
        return self

    def to_measurement(self) -> WheelMeasurement:
        return adapt_tpms(
            external_event_id=self.external_event_id,
            measured_at=self.measured_at,
            pressure=self.pressure,
            unit=self.unit,
            temperature_c=self.temperature_c,
        )


class TpmsMessage(TpmsRequest):
    """Événement unitaire d'une passerelle ; le capteur est résolu dans la passerelle authentifiée."""

    sensor_external_id: Annotated[str, Field(min_length=1, max_length=120)]


def _decode[T: TpmsRequest](payload: bytes, model: type[T]) -> T:
    if not isinstance(payload, bytes) or not 0 < len(payload) <= MAX_TPMS_PAYLOAD_BYTES:
        raise AppError("VALIDATION_ERROR", message_fr="Message TPMS vide ou trop volumineux.")
    try:
        # Pydantic retiendrait la dernière occurrence d'une clé répétée : unicité vérifiée avant.
        json.loads(payload, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        return model.model_validate_json(payload)
    except (ValueError, UnicodeDecodeError, RecursionError, ValidationError):
        raise AppError("VALIDATION_ERROR", message_fr="Message TPMS invalide.") from None


def decode_tpms_payload(payload: bytes) -> WheelMeasurement:
    """Décoder un corps JSON non fiable ; message neutre, sans écho du contenu."""
    return _decode(payload, TpmsRequest).to_measurement()


def decode_tpms_message(payload: bytes) -> TpmsMessage:
    """Même contrat borné, avec la référence externe du capteur exigée par la route HTTP."""
    return _decode(payload, TpmsMessage)
