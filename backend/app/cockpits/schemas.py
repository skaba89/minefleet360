"""Cockpits de direction par rôle (FINAL99 P9-23) : contrat de lecture (docs/COCKPITS.md)."""

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.site_objectives.schemas import IndicatorEvaluation

CockpitCode = Literal["DIRECTION", "FINANCE", "OPERATIONS", "MAINTENANCE", "DISPATCH", "HSE", "FUEL"]
# OK : valeur exacte ; PARTIAL : valeur minimale ou non arrêtée (jamais comparée à un objectif) ;
# NO_DATA : rien de mesuré (jamais un zéro) ; METHOD_NOT_VALIDATED : aucun chiffre sans méthode approuvée.
CardStatus = Literal["OK", "PARTIAL", "NO_DATA", "METHOD_NOT_VALIDATED"]
# PERIOD : du début à la fin de la période ; ROLLING : N jours glissants jusqu'à l'instant de lecture ;
# INSTANT : état présent, sans période ; NONE : aucune valeur calculée.
PeriodKind = Literal["PERIOD", "ROLLING", "INSTANT", "NONE"]
ObjectivesState = Literal["AVAILABLE", "SITE_REQUIRED", "NOT_AUTHORIZED"]


class CardOut(BaseModel):
    code: str
    title: str
    module: str
    status: CardStatus
    value: Decimal | None
    unit: str | None
    # Nombre de décimales d'affichage ; la valeur n'est pas arrondie à l'affichage côté serveur.
    digits: int
    # Vrai seulement pour une valeur exacte : un minimum n'est jamais comparé à un objectif.
    comparable: bool
    detail: str
    definition: str
    source: str
    period: PeriodKind
    link: str
    # Présent si un site est choisi, que l'indicateur a un objectif possible et que le compte le lit.
    objective: IndicatorEvaluation | None = None


class CockpitSummary(BaseModel):
    code: CockpitCode
    title: str


class CockpitOut(BaseModel):
    available: list[CockpitSummary]
    cockpit: CockpitCode | None
    title: str | None
    site_id: uuid.UUID | None
    period_days: int
    period_start: AwareDatetime
    period_end: AwareDatetime
    objectives: ObjectivesState
    cards: list[CardOut]
    # Cartes du cockpit absentes faute de droit de lecture sur leur module ou sur le site choisi.
    hidden_cards: int
