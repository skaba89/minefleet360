"""Strict API contracts for survey tolerance qualifications (Phase 11).

The propose body mirrors the service bounds exactly (finite non-negative
values, bounded provenance strings, past survey date); the service re-validates
everything so a schema drift can never weaken the lifecycle rules.
"""

from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.http import StrictModel
from app.dispatch.mining_tolerance_read import QualificationSummary


class ToleranceQualificationPropose(StrictModel):
    tolerance_m: float = Field(ge=0, allow_inf_nan=False)
    survey_source: str = Field(min_length=1, max_length=100)
    measurement_method: str = Field(min_length=1, max_length=100)
    instrument_precision_m: float = Field(ge=0, allow_inf_nan=False)
    surveyed_on: date
    referential_version: str = Field(min_length=1, max_length=100)
    justification: str = Field(min_length=1, max_length=500)
    responsible_user_id: UUID


class ToleranceQualificationCreated(BaseModel):
    qualification_id: UUID
    status: Literal["PROPOSED"]


class ToleranceQualificationDecisionOut(BaseModel):
    qualification_id: UUID
    status: Literal["APPROVED", "RETIRED"]


class SurveyorOut(BaseModel):
    """Minimal responsible-surveyor entry for the propose form picker."""

    user_account_id: UUID
    display_name: str


class ToleranceQualificationOut(BaseModel):
    """One qualification of the site listing; a report may only reference an
    APPROVED one, but the listing stays historical and shows every status."""

    qualification_id: UUID
    status: Literal["PROPOSED", "APPROVED", "RETIRED"]
    tolerance_m: float
    survey_source: str
    measurement_method: str
    instrument_precision_m: float
    surveyed_on: date
    responsible_user_id: UUID
    referential_version: str
    justification: str
    proposed_by: UUID
    approved_by: UUID | None
    created_at: datetime
    approved_at: datetime | None
    retired_at: datetime | None

    @classmethod
    def from_summary(cls, summary: QualificationSummary) -> "ToleranceQualificationOut":
        return cls(
            qualification_id=summary.qualification_id,
            status=summary.status,
            tolerance_m=summary.tolerance_m,
            survey_source=summary.survey_source,
            measurement_method=summary.measurement_method,
            instrument_precision_m=summary.instrument_precision_m,
            surveyed_on=summary.surveyed_on,
            responsible_user_id=summary.responsible_user_id,
            referential_version=summary.referential_version,
            justification=summary.justification,
            proposed_by=summary.proposed_by,
            approved_by=summary.approved_by,
            created_at=summary.created_at,
            approved_at=summary.approved_at,
            retired_at=summary.retired_at,
        )
