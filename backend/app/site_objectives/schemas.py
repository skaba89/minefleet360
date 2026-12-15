"""Objectifs par site (FINAL99 P7, lot 17) : contrats d'entrée et de sortie (docs/OBJECTIFS_SITES.md)."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field

from app.core.http import StrictModel

IndicatorCode = Literal[
    "TECHNICAL_AVAILABILITY",
    "MTBF",
    "MTTR",
    "UTILIZATION",
    "PRODUCTIVITY",
    "CYCLE_TIME",
    "FUEL_DISTRIBUTED",
    "OPERATING_COST",
]
Direction = Literal["INCREASE", "DECREASE"]
Action = Literal["DEFINE", "WITHDRAW"]
# NOT_DEFINED : aucun objectif sur toute la période ; DEFINED : un seul objectif, inchangé sur la période ;
# CHANGED_DURING_PERIOD : défini, modifié, retiré ou expiré pendant la période (aucun écart n'est calculé).
EvaluationStatus = Literal["NOT_DEFINED", "DEFINED", "CHANGED_DURING_PERIOD"]


class ObjectiveCreate(StrictModel):
    indicator: IndicatorCode
    action: Action = "DEFINE"
    # Dernière version connue de cet objectif (0 s'il n'en a jamais eu) : une saisie concurrente donne 409.
    expected_version: int = Field(ge=0)
    target_value: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=3)
    # Unité de la définition de l'indicateur ; pour le coût, la devise (code ISO, aucune conversion).
    unit: str | None = Field(default=None, max_length=8)
    direction: Direction | None = None
    # Durée de référence d'un total (litres, coût) : 7, 30 ou 90 jours ; absente pour un taux ou une moyenne.
    period_days: Literal[7, 30, 90] | None = None
    # Absente : effet immédiat. Jamais dans le passé : un objectif passé ne se réécrit pas.
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    reason: str = Field(min_length=3, max_length=500)


class ObjectiveVersion(BaseModel):
    site_objective_id: UUID
    site_id: UUID
    indicator: IndicatorCode
    version: int
    action: Action
    target_value: Decimal | None
    unit: str | None
    direction: Direction | None
    period_days: int | None
    valid_from: AwareDatetime
    valid_until: AwareDatetime | None
    reason: str
    created_by: UUID
    created_by_name: str | None
    created_at: AwareDatetime


class IndicatorObjectives(BaseModel):
    indicator: IndicatorCode
    label: str
    # Unité imposée par la définition ; None pour le coût (devise choisie à la saisie).
    unit: str | None
    period_bound: bool
    # Le compte peut-il saisir une nouvelle version pour cet indicateur sur ce site ?
    can_manage: bool
    latest_version: int
    # Objectif en vigueur maintenant ; None : « objectif non défini ».
    current: ObjectiveVersion | None
    # Toutes les versions, de la plus récente à la plus ancienne (ajout seul).
    history: list[ObjectiveVersion]


class SiteObjectivesOut(BaseModel):
    site_id: UUID
    generated_at: AwareDatetime
    indicators: list[IndicatorObjectives]


class IndicatorEvaluation(BaseModel):
    indicator: IndicatorCode
    status: EvaluationStatus
    # Présent seulement si DEFINED : le même objectif couvre toute la période.
    objective: ObjectiveVersion | None
    # Pour information : objectif en vigueur juste avant la fin de la période (aucun écart n'en est tiré si la
    # période n'est pas entièrement couverte par lui).
    in_force_at_end: ObjectiveVersion | None


class EvaluationOut(BaseModel):
    site_id: UUID
    period_start: AwareDatetime
    period_end: AwareDatetime
    indicators: list[IndicatorEvaluation]
