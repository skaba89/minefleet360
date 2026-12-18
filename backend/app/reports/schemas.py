"""Rapports périodiques (FINAL99 P9-21) : contrat de lecture (docs/REPORTS.md)."""

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel

from app.cockpits.schemas import CardStatus

ReportCode = Literal[
    "DIRECTION", "PRODUCTION", "MAINTENANCE", "FUEL", "HSE", "GPS", "DATA_QUALITY", "PROFITABILITY"
]
# Mêmes natures que les cockpits, plus LAST_24H : fenêtre fixe de 24 h de la source GPS (`GET /gps/metrics`),
# quelle que soit la durée choisie.
ItemPeriod = Literal["PERIOD", "ROLLING", "INSTANT", "NONE", "LAST_24H"]

COMPUTED_BY = "Chiffres calculés par l'application (aucune saisie, aucune IA), à partir des écrans d'origine."


class ReportFigure(BaseModel):
    """Un chiffre lu dans son module d'origine ; mêmes statuts que les cartes des cockpits."""

    code: str
    title: str
    module: str
    status: CardStatus
    value: Decimal | None
    unit: str | None
    digits: int
    detail: str
    definition: str
    source: str
    period: ItemPeriod
    link: str


class ReportTable(BaseModel):
    """Tableau recopié champ à champ depuis la source ; cellules en texte, vide = valeur absente."""

    code: str
    title: str
    definition: str
    source: str
    period: ItemPeriod
    columns: list[str]
    rows: list[list[str | None]]
    # Vrai si la source a plus de lignes que le rapport n'en recopie (`row_limit`).
    truncated: bool
    limits: list[str]


class ReportSection(BaseModel):
    code: str
    title: str
    module: str
    figures: list[ReportFigure]
    tables: list[ReportTable]
    # Route (permission) de chaque source lue pour cette section.
    sources: list[str]
    limits: list[str]


class ReportSite(BaseModel):
    site_id: uuid.UUID
    code: str
    name: str


class ReportSummary(BaseModel):
    code: ReportCode
    title: str


class ReportOut(BaseModel):
    available: list[ReportSummary]
    report: ReportCode | None
    title: str | None
    site_id: uuid.UUID | None
    # Site choisi, ou sites couverts par le droit de lecture des rapports ; chaque section n'utilise que
    # les sites que la permission de son module couvre.
    sites: list[ReportSite]
    period_days: int
    period_start: AwareDatetime
    period_end: AwareDatetime
    generated_at: AwareDatetime
    computed_by: str
    sections: list[ReportSection]
    # Éléments (chiffres ou tableaux) retirés faute de droit sur leur module ou sur le site choisi.
    hidden_items: int
    # Sections entièrement retirées pour la même raison (titres seulement, sans valeur).
    hidden_sections: list[str]
    limits: list[str]
