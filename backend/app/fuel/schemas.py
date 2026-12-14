import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from app.core.http import Page, StrictModel

FuelType = Literal["DIESEL", "PETROL"]
MeterKind = Literal["ODOMETER", "HOUR_METER"]
Decision = Literal["APPROVED", "REJECTED"]
RejectReason = Literal["WRONG_VEHICLE", "INVALID_QUANTITY", "OTHER"]
StocktakeReason = Literal["MEASUREMENT", "LOSS", "DATA_CORRECTION", "OTHER"]
Currency = Literal["GNF", "USD", "EUR"]
PurchaseRejectReason = Literal["BUDGET", "SUPPLIER", "QUANTITY", "OTHER"]
PumpReadingSource = Literal["MANUAL", "DEVICE"]


class TankCreate(StrictModel):
    site_id: uuid.UUID
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    fuel_type: FuelType
    capacity_liters: Decimal = Field(gt=0, le=2_000_000, max_digits=12, decimal_places=3)
    low_stock_threshold_liters: Decimal | None = Field(
        default=None, gt=0, le=2_000_000, max_digits=12, decimal_places=3
    )

    @model_validator(mode="after")
    def threshold_within_capacity(self) -> "TankCreate":
        if (
            self.low_stock_threshold_liters is not None
            and self.low_stock_threshold_liters > self.capacity_liters
        ):
            raise ValueError("Le seuil d'alerte ne peut pas dépasser la capacité de la cuve.")
        return self


class ThresholdUpdate(StrictModel):
    low_stock_threshold_liters: Decimal | None = Field(
        default=None, gt=0, le=2_000_000, max_digits=12, decimal_places=3
    )


class PumpCreate(StrictModel):
    fuel_tank_id: uuid.UUID
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    name: str = Field(min_length=2, max_length=120)


class PumpAnomalyToleranceUpdate(StrictModel):
    tolerance_liters: Decimal = Field(ge=0, le=1_000, max_digits=12, decimal_places=3)
    tolerance_percent: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)


class PumpMeterReadingCreate(StrictModel):
    cumulative_liters: Decimal = Field(ge=0, le=9_999_999_999_999, max_digits=16, decimal_places=3)
    measured_at: AwareDatetime
    source: PumpReadingSource
    source_reference: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9/_ .:-]{1,80}$")


class ReceiptCreate(StrictModel):
    liters: Decimal = Field(gt=0, le=2_000_000, max_digits=12, decimal_places=3)
    reference: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/_ .-]{1,60}$")
    occurred_at: AwareDatetime


class StocktakeCreate(StrictModel):
    counted_liters: Decimal = Field(ge=0, le=2_000_000, max_digits=12, decimal_places=3)
    reference: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/_ .-]{1,60}$")
    reason_code: StocktakeReason
    occurred_at: AwareDatetime


class SupplierCreate(StrictModel):
    site_id: uuid.UUID
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,32}$")
    name: str = Field(min_length=2, max_length=120)


class PurchaseCreate(StrictModel):
    fuel_supplier_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    reference: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/_ .-]{1,60}$")
    quantity_liters: Decimal = Field(gt=0, le=2_000_000, max_digits=12, decimal_places=3)
    unit_price: Decimal = Field(gt=0, le=9_999_999_999_999, max_digits=16, decimal_places=2)
    currency: Currency
    ordered_at: AwareDatetime


class PurchaseDecisionCreate(StrictModel):
    decision: Decision
    reason_code: PurchaseRejectReason | None = None

    @model_validator(mode="after")
    def reason_matches_decision(self) -> "PurchaseDecisionCreate":
        if (self.decision == "REJECTED") != (self.reason_code is not None):
            raise ValueError("Un refus exige un motif et une approbation n'en accepte pas.")
        return self


class PurchaseReceiptCreate(StrictModel):
    liters: Decimal = Field(gt=0, le=2_000_000, max_digits=12, decimal_places=3)
    delivery_reference: str = Field(min_length=1, max_length=60, pattern=r"^[A-Za-z0-9/_ .-]{1,60}$")
    occurred_at: AwareDatetime


class IssueCreate(StrictModel):
    fuel_tank_id: uuid.UUID
    fuel_pump_id: uuid.UUID | None = None
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    liters: Decimal = Field(gt=0, le=100_000, max_digits=12, decimal_places=3)
    meter_kind: MeterKind | None = None
    meter_value: Decimal | None = Field(default=None, ge=0, le=999_999_999, max_digits=12, decimal_places=1)
    full_tank: bool = False
    requested_at: AwareDatetime

    @model_validator(mode="after")
    def full_tank_requires_meter(self) -> "IssueCreate":
        if self.full_tank and (self.meter_kind is None or self.meter_value is None):
            raise ValueError("Un plein complet exige un relevé de compteur.")
        return self


class DecisionCreate(StrictModel):
    decision: Decision
    reason_code: RejectReason | None = None

    @model_validator(mode="after")
    def reason_matches_decision(self) -> "DecisionCreate":
        if (self.decision == "REJECTED") != (self.reason_code is not None):
            raise ValueError("Un refus exige un motif et une approbation n'en accepte pas.")
        return self


class TankOut(BaseModel):
    fuel_tank_id: uuid.UUID
    site_id: uuid.UUID
    code: str
    fuel_type: FuelType
    capacity_liters: Decimal
    low_stock_threshold_liters: Decimal | None
    low_stock: bool
    balance_liters: Decimal
    reserved_liters: Decimal
    available_liters: Decimal


class FuelPumpOut(BaseModel):
    fuel_pump_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    tank_code: str
    fuel_type: FuelType
    code: str
    name: str
    anomaly_tolerance_liters: Decimal
    anomaly_tolerance_percent: Decimal


class FuelPumpMeterReadingOut(BaseModel):
    fuel_pump_meter_reading_id: uuid.UUID
    site_id: uuid.UUID
    fuel_pump_id: uuid.UUID
    cumulative_liters: Decimal
    measured_at: datetime
    source: PumpReadingSource
    source_reference: str
    recorded_by: uuid.UUID
    recorded_at: datetime


class FuelPumpReconciliationOut(BaseModel):
    fuel_pump_id: uuid.UUID
    start_reading_id: uuid.UUID
    end_reading_id: uuid.UUID
    interval_start_at: datetime
    interval_end_at: datetime
    start_meter_liters: Decimal
    end_meter_liters: Decimal
    meter_delta_liters: Decimal
    approved_issue_liters: Decimal
    variance_liters: Decimal
    variance_percent: Decimal
    tolerance_liters: Decimal
    tolerance_percent: Decimal
    is_anomaly: bool


class FuelSupplierOut(BaseModel):
    fuel_supplier_id: uuid.UUID
    site_id: uuid.UUID
    code: str
    name: str


class FuelPurchaseOrderOut(BaseModel):
    fuel_purchase_order_id: uuid.UUID
    site_id: uuid.UUID
    fuel_supplier_id: uuid.UUID
    supplier_code: str
    supplier_name: str
    fuel_tank_id: uuid.UUID
    tank_code: str
    fuel_type: FuelType
    reference: str
    quantity_liters: Decimal
    received_liters: Decimal
    remaining_liters: Decimal
    unit_price: Decimal
    total_amount: Decimal
    currency: Currency
    ordered_at: datetime
    created_by: uuid.UUID
    created_at: datetime
    status: Literal["PENDING_APPROVAL", "REJECTED", "APPROVED", "PARTIALLY_RECEIVED", "RECEIVED"]
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reason_code: PurchaseRejectReason | None


class FuelPurchaseReceiptOut(BaseModel):
    fuel_purchase_receipt_id: uuid.UUID
    fuel_purchase_order_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    liters: Decimal
    delivery_reference: str
    occurred_at: datetime
    recorded_by: uuid.UUID
    recorded_at: datetime


class FuelIssueOut(BaseModel):
    fuel_issue_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    tank_code: str
    fuel_type: FuelType
    fuel_pump_id: uuid.UUID | None
    pump_code: str | None
    vehicle_id: uuid.UUID
    vehicle_fleet_number: str
    driver_id: uuid.UUID
    liters: Decimal
    meter_kind: MeterKind | None
    meter_value: Decimal | None
    full_tank: bool
    requested_at: datetime
    requested_by: uuid.UUID
    status: Literal["PENDING_APPROVAL", "APPROVED", "REJECTED"]
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    reason_code: str | None


class FuelReceiptOut(BaseModel):
    fuel_stock_movement_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    liters: Decimal
    reference: str
    occurred_at: datetime
    recorded_by: uuid.UUID
    recorded_at: datetime


class FuelStocktakeOut(BaseModel):
    fuel_stocktake_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    tank_code: str
    expected_liters: Decimal
    counted_liters: Decimal
    delta_liters: Decimal
    reference: str
    reason_code: StocktakeReason
    occurred_at: datetime
    recorded_by: uuid.UUID
    recorded_at: datetime


class FuelStockAlertOut(BaseModel):
    fuel_stock_alert_id: uuid.UUID
    site_id: uuid.UUID
    fuel_tank_id: uuid.UUID
    tank_code: str
    fuel_type: FuelType
    threshold_liters: Decimal
    balance_liters: Decimal
    triggered_at: datetime
    acknowledged_by: uuid.UUID | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    resolution_balance_liters: Decimal | None


ConsumptionDirection = Literal["HIGH", "LOW"]


class FuelConsumptionOut(BaseModel):
    fuel_issue_id: uuid.UUID
    vehicle_id: uuid.UUID
    vehicle_fleet_number: str
    site_id: uuid.UUID
    fuel_type: FuelType
    meter_kind: MeterKind
    interval_start_at: datetime
    interval_end_at: datetime
    start_meter_value: Decimal
    end_meter_value: Decimal
    meter_delta: Decimal
    fuel_liters: Decimal
    rate_liters_per_unit: Decimal
    comparison_median_rate: Decimal | None
    comparison_interval_count: int
    is_anomaly: bool
    # Sens de l'écart ; None : dans la référence, ou non évaluable (référence absente).
    direction: ConsumptionDirection | None


# Points factuels à vérifier d'abord ; aucun ne désigne une cause ni une personne.
ConsumptionCheck = Literal[
    "UNMETERED_FILL",  # au moins un ravitaillement sans relevé de compteur dans la période
    "SHORT_INTERVAL",  # progression du compteur inférieure à la moitié de l'habituelle : taux peu fiable
    "LONG_INTERVAL",  # progression supérieure au double : compteur ou plein manquant à vérifier
    "REPEATED",  # la période précédente du même engin était déjà en écart dans le même sens
]


# Aucun classement n'accuse : l'outil constate, une personne vérifie.
ConsumptionOutcome = Literal["EXPLAINED", "DATA_ERROR", "MECHANICAL_CHECK", "MONITOR"]


class ConsumptionGapReview(BaseModel):
    """Dernière vérification ; son commentaire et son auteur sont dans l'historique (`fuel.anomaly.read`)."""

    fuel_consumption_review_id: uuid.UUID
    outcome: ConsumptionOutcome
    reviewed_at: datetime
    # Le calcul a changé depuis : l'écart est à vérifier de nouveau.
    outdated: bool


class FuelGapRef(StrictModel):
    """Écart de consommation : ravitaillement qui termine la période, et compteur utilisé."""

    fuel_issue_id: uuid.UUID
    meter_kind: MeterKind


class ConsumptionGapOrder(BaseModel):
    """Dernière demande à l'atelier ; l'ordre lui-même demande `maintenance.work_order.read` sur son site."""

    linked_at: datetime
    work_order_id: uuid.UUID | None
    number: int | None
    status: str | None


class ConsumptionGapOut(FuelConsumptionOut):
    # Litres servis moins ceux de la référence sur la même progression : négatif si trop bas.
    excess_liters: Decimal
    excess_percent: Decimal
    usual_meter_delta: Decimal
    fill_count: int
    unmetered_fill_count: int
    consecutive_count: int
    checks: list[ConsumptionCheck]
    review: ConsumptionGapReview | None
    work_order: ConsumptionGapOrder | None


class ConsumptionReviewOut(Page[ConsumptionGapOut]):
    """Écarts à examiner, et engins que la règle n'a pas pu évaluer : ils ne sont pas « normaux »."""

    period_start_at: datetime
    period_end_at: datetime
    # Écarts sans action restante dans la période, masqués sauf demande contraire.
    reviewed_count: int
    vehicles_assessed: int
    # Au moins une période calculée, mais moins de trois périodes précédentes comparables.
    vehicles_insufficient_history: int
    # Aucune période calculable : pas deux pleins complets avec un compteur en progression.
    vehicles_without_interval: int


class FuelDashboardVehicleOut(BaseModel):
    vehicle_id: uuid.UUID
    vehicle_fleet_number: str
    site_id: uuid.UUID
    liters: Decimal


class FuelDashboardSiteOut(BaseModel):
    site_id: uuid.UUID
    site_code: str
    site_name: str
    liters: Decimal


class FuelDashboardDailyOut(BaseModel):
    day: date
    distributed_liters: Decimal
    received_liters: Decimal


class FuelDashboardOut(BaseModel):
    period_start: datetime
    period_end: datetime
    distributed_liters: Decimal
    received_liters: Decimal
    stocktake_variance_liters: Decimal
    qualified_anomaly_variance_liters: Decimal
    open_anomaly_cases: int
    closed_anomaly_cases: int
    average_resolution_hours: Decimal | None
    active_stock_alerts: int
    unacknowledged_stock_alerts: int
    vehicle_consumption: list[FuelDashboardVehicleOut]
    site_consumption: list[FuelDashboardSiteOut]
    daily_trend: list[FuelDashboardDailyOut]
