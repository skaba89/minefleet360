"""API analytique des data marts (FINAL99 P11-11) : contrat de lecture (DATA_ENGINEERING_ARCHITECTURE §10.8).

Les lignes sont celles des vues de la migration 0116, champ pour champ (sans `tenant_id`), plus les seuls
libellés de dimension utiles à la lecture (code de site, numéro de parc, code de matière). Aucune personne.
"""

import uuid
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel

Fact = Literal["production", "fuel", "maintenance", "availability"]


class MartFreshness(BaseModel):
    # Instant du calcul : les faits sont des vues, recalculées à chaque lecture (aucune copie, aucun retard).
    computed_at: AwareDatetime
    # Dernier enregistrement source qui alimente le fait, sur le périmètre de sites lu (toutes dates) ;
    # None : aucune donnée source.
    last_source_at: AwareDatetime | None
    materialized: bool


class MartProvenance(BaseModel):
    source: str
    source_kind: Literal["VIEW", "FUNCTION"]
    migration: str
    rule_version: str
    source_tables: list[str]
    # Route de l'écran de référence avec laquelle le fait est réconcilié (tests).
    reconciles_with: str
    grain: str
    day_basis: str


class MartPageBase(BaseModel):
    fact: Fact
    period_from: date
    period_to: date
    site_id: uuid.UUID | None
    page: int
    page_size: int
    total: int
    freshness: MartFreshness
    provenance: MartProvenance
    limits: list[str]


class ProductionRow(BaseModel):
    day: date
    site_id: uuid.UUID
    site_code: str
    material_id: uuid.UUID
    material_code: str | None
    rotations_completed: int
    cycle_seconds_total: Decimal
    measured_rotations: int
    measured_net_kg: int
    pending_rotations: int
    pending_net_kg: int
    unweighed_rotations: int
    overload_tickets: int
    rule_version: str


class FuelRow(BaseModel):
    day: date
    site_id: uuid.UUID
    site_code: str
    vehicle_id: uuid.UUID
    fleet_number: str | None
    issues_requested: int
    approved_issues: int
    approved_liters: Decimal
    approved_full_tank_issues: int
    rejected_issues: int
    pending_issues: int
    pending_liters: Decimal
    rule_version: str


class MaintenanceRow(BaseModel):
    day: date
    site_id: uuid.UUID
    site_code: str
    vehicle_id: uuid.UUID
    fleet_number: str | None
    work_orders_closed: int
    corrective_closed: int
    corrective_repair_seconds: Decimal
    labour_minutes: int
    parts_issues_valued: int
    parts_issues_unvalued: int
    # None : plusieurs devises le même jour (aucune somme entre devises).
    parts_cost_known: Decimal | None
    parts_currency: str | None
    rule_version: str


class AvailabilityRow(BaseModel):
    day: date
    site_id: uuid.UUID
    site_code: str
    vehicle_id: uuid.UUID
    fleet_number: str | None
    service_seconds: Decimal
    downtime_seconds: Decimal
    failures: int
    rule_version: str


class ProductionPage(MartPageBase):
    items: list[ProductionRow]


class FuelPage(MartPageBase):
    items: list[FuelRow]


class MaintenancePage(MartPageBase):
    items: list[MaintenanceRow]


class AvailabilityPage(MartPageBase):
    items: list[AvailabilityRow]
