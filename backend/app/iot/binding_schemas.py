"""Contrats des associations capteur-roue ; site et pneu sont déduits des fiches, jamais reçus."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from app.core.http import StrictModel

CloseReason = Literal["SENSOR_REMOVED", "SENSOR_FAILED", "VEHICLE_OUT_OF_SERVICE", "ENTRY_ERROR", "OTHER"]
# Motifs posés par l'application : remplacement et démontage du pneu.
RecordedCloseReason = CloseReason | Literal["REPLACED", "TYRE_DISMOUNTED"]


class BindingCreate(StrictModel):
    sensor_id: UUID
    vehicle_id: UUID
    position_code: str = Field(pattern=r"^[A-Z0-9-]{1,16}$")
    valid_from: AwareDatetime
    replace: bool = Field(
        default=False,
        description="Clore au même instant les associations ouvertes du capteur, de la position et du pneu.",
    )


class BindingClose(StrictModel):
    valid_to: AwareDatetime
    reason: CloseReason


class BindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    binding_id: UUID
    site_id: UUID = Field(description="Site au moment du montage.")
    sensor_id: UUID
    vehicle_id: UUID
    tyre_id: UUID | None
    position_code: str
    valid_from: datetime
    valid_to: datetime | None
    created_at: datetime
    created_by: UUID | None
    closed_at: datetime | None
    closed_by: UUID | None
    close_reason: RecordedCloseReason | None
