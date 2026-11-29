"""Strict API contracts of the mining vehicle profile approval lifecycle.

The approve body mirrors the service bounds exactly (bounded justification,
tz-aware optional expiry); the service re-validates everything so a schema
drift can never weaken the four-eyes rule.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.http import StrictModel


class VehicleProfileApprovalIn(StrictModel):
    justification: str = Field(min_length=1, max_length=500)
    effective_until: datetime | None = None


class VehicleProfileApprovalOut(BaseModel):
    profile_id: UUID
    vehicle_id: UUID
    version: int
    status: str
