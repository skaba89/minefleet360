"""Diagnostic des données prédictives (P14-07) : ni probabilité, ni score, ni date de panne."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel


class ReadinessCriterionOut(BaseModel):
    code: str
    label: str
    value: Decimal | None
    threshold: Decimal | None
    unit: str
    met: bool
    missing_data: bool
    reason: str


class SymptomCountOut(BaseModel):
    symptom_code: str
    reported: int
    labelled: int
    vehicles_with_labels: int


class ReadinessPrerequisiteOut(BaseModel):
    code: str
    status: Literal["ABSENT"]
    detail: str


class PredictiveReadinessOut(BaseModel):
    method_version: str
    # Aucun statut « qualifié » n'existe : le contrat ne permet pas d'en annoncer un.
    status: Literal["PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT", "PREDICTIVE_NOT_QUALIFIED_NO_MODEL"]
    status_label: str
    model_available: Literal[False]
    cutoff: datetime
    history_start: datetime | None
    reported_failures: int
    labelled_failures: int
    vehicles_in_scope: int
    active_vehicles: int
    by_symptom: list[SymptomCountOut]
    criteria: list[ReadinessCriterionOut]
    prerequisites: list[ReadinessPrerequisiteOut]
    thresholds_qualification: str
