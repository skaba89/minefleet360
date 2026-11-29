import uuid
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool, field_validator


class PhonePointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False, strict=True)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False, strict=True)
    accuracy_m: float = Field(ge=0, le=10000, allow_inf_nan=False, strict=True)
    speed_kmh: float | None = Field(default=None, ge=0, le=250, allow_inf_nan=False, strict=True)
    heading_deg: float | None = Field(default=None, ge=0, lt=360, allow_inf_nan=False, strict=True)
    recorded_at: AwareDatetime


class PhoneStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vehicle_id: uuid.UUID
    consent: StrictBool

    @field_validator("consent")
    @classmethod
    def explicit_consent(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("Le partage doit être explicitement accepté.")
        return value


class PhoneShareOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    phone_share_id: uuid.UUID
    vehicle_id: uuid.UUID
    started_at: datetime
    expires_at: datetime
    stopped_at: datetime | None


class GpsVehicleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    vehicle_id: uuid.UUID
    site_id: uuid.UUID
    fleet_number: str
    registration_number: str | None


class TrackerCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device_id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")


class TrackerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    gps_device_binding_id: uuid.UUID
    device_id: str
    active_from: datetime
    revoked_at: datetime | None


class TrackerProvisionOut(TrackerOut):
    token: str


class DriverAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_account_id: uuid.UUID | None


class DriverAccountOut(BaseModel):
    user_account_id: uuid.UUID | None


class QuarantineOut(BaseModel):
    """Entrée de quarantaine d'un point refusé pour horodatage futur (0094).

    Les deux horodatages sont exposés tels quels, jamais corrigés : le couple
    (recorded_at déclaré par l'équipement, received_at de la passerelle) est
    la preuve du décalage."""

    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    quarantine_id: uuid.UUID = Field(validation_alias="gps_quarantine_id")
    device_id: str
    latitude: float
    longitude: float
    speed_kmh: float | None = None
    accuracy_m: float | None = None
    heading_deg: float | None = None
    recorded_at: AwareDatetime
    received_at: AwareDatetime
    status: str
    discard_reason: str | None = None


class QuarantineDiscardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=500)
