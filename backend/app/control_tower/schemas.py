"""Contrat de la tour de contrôle : un signal est une vue d'un enregistrement de son module d'origine."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.core.http import Page

SignalSource = Literal[
    "GPS_ALERT",
    "WHEEL_REVIEW",
    "FUEL_PUMP_ANOMALY",
    "FUEL_STOCK_ALERT",
    "WORK_ORDER",
    "VEHICLE_IMMOBILIZED",
    "HSE_INCIDENT",
    "MAINTENANCE_DUE",
    "TYRE_ALERT",
    "VEHICLE_DOCUMENT",
    "HSE_ACTION",
    "GPS_QUARANTINE",
    "DRIVER_LICENSE",
    "DRIVER_QUALIFICATION",
    "HSE_INSPECTION",
    "DATA_QUALITY_ANOMALY",
]
SignalCategory = Literal[
    "GEOLOCATION", "WHEEL", "FUEL", "MAINTENANCE", "HSE", "DOCUMENT", "DRIVER", "DATA_QUALITY"
]
# Aucune valeur « alarme certifiée » : rien dans la plateforme ne l'est aujourd'hui.
SignalNature = Literal[
    "STATISTICAL_OBSERVATION",  # valeur calculée comparée à un seuil ou une tolérance
    "TECHNICAL_ANOMALY",  # règle automatique déclenchée par la mesure d'un équipement
    "DECLARED_INCIDENT",  # panne ou événement déclaré par une personne
    "DECLARED_STATUS",  # état ou constat saisi par une personne, sans présumer d'un incident
    "DEADLINE",  # échéance atteinte ou dépassée, sans présumer d'une panne
]
# Valeurs d'origine, non converties d'un module à l'autre (NORMAL : atelier ; MEDIUM : HSE).
SignalSeverity = Literal["CRITICAL", "HIGH", "MEDIUM", "NORMAL", "LOW"]
# UNTRACKED : la source n'enregistre aucune prise en charge.
SignalState = Literal["NEW", "IN_PROGRESS", "UNTRACKED"]
# Signal que personne n'a pris en compte dans les délais de `reminders.RULES`.
SignalReminder = Literal["REMINDER", "ESCALATED"]


class SignalResponsible(BaseModel):
    """UNTRACKED : la source n'a pas de responsable ; HIDDEN : le module d'origine ne vous le montre pas."""

    status: Literal["ASSIGNED", "UNASSIGNED", "HIDDEN", "UNTRACKED"]
    user_id: uuid.UUID | None = None
    # Nom seulement si le module d'origine l'affiche au même lecteur.
    display_name: str | None = None


class SignalOut(BaseModel):
    source: SignalSource
    # Identifiant de l'enregistrement d'origine, unique pour sa source.
    signal_id: str
    category: SignalCategory
    nature: SignalNature
    code: str | None
    reference: str | None
    severity: SignalSeverity | None
    state: SignalState
    source_state: str
    site_id: uuid.UUID
    vehicle_id: uuid.UUID | None
    vehicle_fleet_number: str | None
    immobilizing: bool | None
    responsible: SignalResponsible
    occurred_at: datetime
    # Échéance déjà enregistrée par le module d'origine : instant à partir duquel elle est dépassée (à l'heure
    # du site pour une date). Absente si le module n'en a pas ; la tour n'en fixe aucune.
    due_at: datetime | None
    overdue: bool
    # Absent si la source n'a pas de délai de rappel, ou si le signal a été pris en compte.
    reminder: SignalReminder | None
    provenance: Literal["PHYSICAL", "SIMULATED"] | None
    # Écran du module d'origine, seul lieu de traitement.
    link: str


class SourceCoverage(BaseModel):
    """Ce que la liste couvre réellement : une source non lue n'est jamais « zéro signal »."""

    source: SignalSource
    category: SignalCategory
    nature: SignalNature
    # PARTIAL : lue sur `covered_site_ids` seulement ; NO_DATA : aucune mesure reçue, donc aucune détection.
    status: Literal["AVAILABLE", "PARTIAL", "NO_DATA", "NOT_AUTHORIZED"]
    covered_site_ids: list[uuid.UUID] | None = None


class SignalPage(Page[SignalOut]):
    generated_at: datetime
    sources: list[SourceCoverage]


class SiteSourceOverview(BaseModel):
    """Une source sur un site. Compteurs nuls (`null`) quand la source n'est pas lue : jamais un zéro."""

    source: SignalSource
    category: SignalCategory
    # NO_DATA : aucune mesure reçue sur ce site, donc aucune détection possible.
    status: Literal["AVAILABLE", "NO_DATA", "NOT_AUTHORIZED"]
    open: int | None
    new: int | None
    # Criticité « CRITICAL » du module d'origine ; `null` si la source n'attribue aucune criticité.
    critical: int | None
    oldest_open_at: datetime | None
    # Sources automatiques seulement : horodatage de la mesure la plus récente encore conservée.
    last_measured_at: datetime | None


class SiteOverview(BaseModel):
    site_id: uuid.UUID
    site_status: str
    sources: list[SiteSourceOverview]


class SiteOverviewPage(Page[SiteOverview]):
    generated_at: datetime
