"""Analyses carburant déterministes (P9-13), sans modèle de langage.

Trois lectures, recalculées à chaque appel, bornées au tenant (RLS) et aux sites autorisés :

1. écarts statistiques de consommation, par engin (périodes entre pleins complets comparées à l'historique
   du MÊME engin) et par site (volume distribué sur 7 jours comparé aux semaines précédentes du site) ;
   méthode : médiane et écart absolu médian (MAD), refus de conclure sous un effectif minimal ;
2. prévision de consommation et de stock par cuve, seulement si l'historique permet une évaluation
   temporelle : moyenne journalière apprise sur 28 jours, testée sur les 7 jours suivants, plusieurs fois ;
3. suggestion de réapprovisionnement explicable (stock, consommation, délai) : jamais une commande.

Un écart est une anomalie à vérifier par une personne ; il ne désigne ni une cause ni un conducteur.
Tous les seuils sont des valeurs de travail, non validées par un exploitant (docs/FUEL_INVENTORY.md).
"""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_FLOOR, Decimal
from itertools import groupby
from statistics import median
from typing import Any

from sqlalchemy import Date, DateTime, case, cast, func, literal, select, true
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.fleet.models import Vehicle
from app.fuel.consumption import METERS, intervals_of, recent_approved_issues
from app.fuel.models import (
    FuelIssue,
    FuelIssueDecision,
    FuelPurchaseDecision,
    FuelPurchaseOrder,
    FuelPurchaseReceipt,
    FuelStockMovement,
    FuelTank,
)
from app.organization.models import Site

METHOD_VERSION = "fuel-analysis-v1"
ZERO = Decimal("0")
LITERS = Decimal("0.001")
SCORE = Decimal("0.01")
DAYS = Decimal("0.1")
WEEK = timedelta(days=7)

# --- Écarts (valeurs de travail) ---------------------------------------------------------------------------
# Score robuste = (valeur − médiane) / (1,4826 × MAD). 1,4826 rend le MAD comparable à un écart-type pour
# une distribution normale ; 3,5 est le seuil usuel du « score z modifié » (Iglewicz et Hoaglin).
MAD_SCALE = Decimal("1.4826")
ROBUST_THRESHOLD = Decimal("3.5")
# Dispersion minimale retenue : 5 % de la médiane. Sans ce plancher, un historique très régulier (MAD nul)
# signalerait le moindre écart.
SCALE_FLOOR_SHARE = Decimal("0.05")
VEHICLE_MIN_INTERVALS = 6  # périodes antérieures comparables exigées pour conclure
VEHICLE_HISTORY_INTERVALS = 12  # au plus (consumption.PREVIOUS_RATES_KEPT)
SITE_MIN_WEEKS = 6
SITE_HISTORY_WEEKS = 12
VEHICLE_ROWS = 100  # lignes engins renvoyées au plus ; le total reste annoncé

# --- Prévision (valeurs de travail) ------------------------------------------------------------------------
TRAIN_DAYS = 28
TEST_DAYS = 7  # aussi l'horizon de la prévision affichée
MAX_FOLDS = 4
MIN_FOLDS = 2
MIN_HISTORY_DAYS = TRAIN_DAYS + TEST_DAYS * MIN_FOLDS
HIGH_ERROR_SHARE = Decimal("0.5")

DEFAULT_LEAD_TIME_DAYS = 3


@dataclass
class _VehicleRow:
    vehicle_id: uuid.UUID
    fleet_number: str
    site_id: uuid.UUID
    liters: Decimal = ZERO
    fill_count: int = 0
    sites: set[uuid.UUID] = field(default_factory=set)
    intervals_in_period: int = 0
    intervals_assessed: int = 0
    deviation_count: int = 0
    latest_end: datetime | None = None
    latest_kind: str | None = None
    latest: dict[str, Any] | None = None


def robust_check(value: Decimal, history: Sequence[Decimal], minimum: int) -> dict[str, Any]:
    """Compare `value` à son historique ; « données insuffisantes » sous `minimum` points."""
    base: dict[str, Any] = {"value": value, "sample_size": len(history), "minimum_sample_size": minimum}
    if len(history) < minimum:
        return {**base, "status": "INSUFFICIENT_DATA", "median": None, "mad": None, "score": None}
    center = Decimal(median(history))
    mad = Decimal(median(abs(item - center) for item in history))
    scale = max(MAD_SCALE * mad, SCALE_FLOOR_SHARE * abs(center))
    score: Decimal | None = None
    if scale > ZERO:
        score = ((value - center) / scale).quantize(SCORE)
        high, low = score > ROBUST_THRESHOLD, score < -ROBUST_THRESHOLD
    else:  # historique entièrement nul : tout volume non nul s'en écarte
        high, low = value > center, value < center
    status = "DEVIATION_HIGH" if high else "DEVIATION_LOW" if low else "WITHIN_RANGE"
    return {
        **base,
        "status": status,
        "median": center.quantize(LITERS),
        "mad": mad.quantize(LITERS),
        "score": score,
    }


def _site_condition(
    column: InstrumentedAttribute[uuid.UUID], auth: Authorized, site_id: uuid.UUID | None
) -> ColumnElement[bool]:
    if site_id is not None:
        return column == site_id
    if auth.scope.tenant_wide:
        return true()
    return column.in_(auth.scope.site_ids)


def _issued() -> ColumnElement[bool]:
    return FuelStockMovement.movement_type == "ISSUE"


def fuel_analysis(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    start: datetime,
    end: datetime,
    lead_time_days: int,
) -> dict[str, Any]:
    """Analyse complète ; le site demandé a déjà été validé par l'appelant (tenant et portée)."""
    now = auth.clock.now()
    vehicles = _vehicles(auth, site_id, start, end)
    return {
        "method_version": METHOD_VERSION,
        "as_of": now,
        "parameters": {
            "vehicle_minimum_intervals": VEHICLE_MIN_INTERVALS,
            "vehicle_history_intervals": VEHICLE_HISTORY_INTERVALS,
            "site_minimum_weeks": SITE_MIN_WEEKS,
            "site_history_weeks": SITE_HISTORY_WEEKS,
            "robust_score_threshold": ROBUST_THRESHOLD,
            "mad_scale": MAD_SCALE,
            "scale_floor_share": SCALE_FLOOR_SHARE,
            "forecast_train_days": TRAIN_DAYS,
            "forecast_test_days": TEST_DAYS,
            "forecast_max_folds": MAX_FOLDS,
            "forecast_minimum_folds": MIN_FOLDS,
            "high_error_share": HIGH_ERROR_SHARE,
            "lead_time_days": lead_time_days,
        },
        "vehicles": [_vehicle_output(row) for row in _ranked(vehicles)[:VEHICLE_ROWS]],
        "vehicles_total": len(vehicles),
        "sites": _sites(auth, site_id, start, end, vehicles),
        "tanks": _tanks(auth, site_id, now, lead_time_days),
    }


# --- Engins -----------------------------------------------------------------------------------------------


def _vehicles(
    auth: Authorized, site_id: uuid.UUID | None, start: datetime, end: datetime
) -> list[_VehicleRow]:
    """Engins ravitaillés (sorties approuvées) dans la période, sur les sites et engins de la portée."""
    statement = (
        select(
            FuelIssue.vehicle_id,
            Vehicle.fleet_number,
            Vehicle.site_id.label("vehicle_site_id"),
            FuelIssue.site_id,
            func.sum(FuelIssue.liters),
            func.count(),
        )
        .join(
            FuelIssueDecision,
            (FuelIssueDecision.tenant_id == FuelIssue.tenant_id)
            & (FuelIssueDecision.fuel_issue_id == FuelIssue.fuel_issue_id),
        )
        .join(
            Vehicle, (Vehicle.tenant_id == FuelIssue.tenant_id) & (Vehicle.vehicle_id == FuelIssue.vehicle_id)
        )
        .where(
            FuelIssue.tenant_id == auth.tenant_id,
            FuelIssueDecision.decision == "APPROVED",
            FuelIssue.requested_at >= start,
            FuelIssue.requested_at < end,
            _site_condition(FuelIssue.site_id, auth, site_id),
        )
        .group_by(FuelIssue.vehicle_id, Vehicle.fleet_number, Vehicle.site_id, FuelIssue.site_id)
    )
    if not auth.scope.tenant_wide:
        # Même portée que la fiche de consommation : l'engin doit être sur un site de l'utilisateur.
        statement = statement.where(Vehicle.site_id.in_(auth.scope.site_ids))
    rows: dict[uuid.UUID, _VehicleRow] = {}
    for vehicle_id, fleet_number, vehicle_site, issue_site, liters, count in auth.db.execute(statement):
        row = rows.setdefault(vehicle_id, _VehicleRow(vehicle_id, fleet_number, vehicle_site))
        row.liters += Decimal(liters)
        row.fill_count += int(count)
        row.sites.add(issue_site)
    if not rows:
        return []

    def in_scope(site: uuid.UUID) -> bool:
        return site == site_id if site_id is not None else auth.scope.covers_site(site)

    issues = auth.db.execute(recent_approved_issues(auth, list(rows), start))
    for vehicle_id, group in groupby(issues, key=lambda issue: issue.vehicle_id):
        row, history = rows[vehicle_id], list(group)
        for kind in METERS:
            for interval in intervals_of(history, kind):
                ended = interval.end.requested_at
                if not (start <= ended < end and in_scope(interval.end.site_id)):
                    continue
                check = robust_check(
                    interval.rate,
                    interval.previous_rates[-VEHICLE_HISTORY_INTERVALS:],
                    VEHICLE_MIN_INTERVALS,
                )
                row.intervals_in_period += 1
                row.intervals_assessed += check["status"] != "INSUFFICIENT_DATA"
                row.deviation_count += check["status"] in ("DEVIATION_HIGH", "DEVIATION_LOW")
                if row.latest_end is None or ended > row.latest_end:
                    row.latest_end, row.latest_kind, row.latest = ended, kind, check
    return list(rows.values())


def _ranked(rows: list[_VehicleRow]) -> list[_VehicleRow]:
    def key(row: _VehicleRow) -> tuple[Any, ...]:
        score = row.latest["score"] if row.latest and row.latest["score"] is not None else ZERO
        return (-row.deviation_count, -abs(score), -row.liters, row.fleet_number, str(row.vehicle_id))

    return sorted(rows, key=key)


def _vehicle_output(row: _VehicleRow) -> dict[str, Any]:
    return {
        "vehicle_id": row.vehicle_id,
        "vehicle_fleet_number": row.fleet_number,
        "site_id": row.site_id,
        "liters": row.liters.quantize(LITERS),
        "fill_count": row.fill_count,
        "meter_kind": row.latest_kind,
        "intervals_in_period": row.intervals_in_period,
        "intervals_assessed": row.intervals_assessed,
        "deviation_count": row.deviation_count,
        "latest_interval_end_at": row.latest_end,
        "latest": row.latest,
    }


# --- Sites ------------------------------------------------------------------------------------------------


def _sites(
    auth: Authorized,
    site_id: uuid.UUID | None,
    start: datetime,
    end: datetime,
    vehicles: list[_VehicleRow],
) -> list[dict[str, Any]]:
    movement = FuelStockMovement
    scope = _site_condition(movement.site_id, auth, site_id)
    distributed = dict(
        auth.db.execute(
            select(movement.site_id, func.sum(movement.liters))
            .where(
                movement.tenant_id == auth.tenant_id,
                scope,
                _issued(),
                movement.occurred_at >= start,
                movement.occurred_at < end,
            )
            .group_by(movement.site_id)
        ).all()
    )
    # Semaine 0 = les 7 jours qui précèdent la fin de la période ; semaines 1 à 12 = l'historique.
    # Semaine k = [fin − (k+1)×7 j, fin − k×7 j[ (7 jours pile avant la fin : semaine 0).
    anchor = literal(end, DateTime(timezone=True))
    week_index = func.ceil(func.extract("epoch", anchor - movement.occurred_at) / WEEK.total_seconds()) - 1
    weekly: dict[uuid.UUID, dict[int, Decimal]] = defaultdict(dict)
    for site, index, liters in auth.db.execute(
        select(movement.site_id, week_index, func.sum(movement.liters))
        .where(
            movement.tenant_id == auth.tenant_id,
            scope,
            _issued(),
            movement.occurred_at >= end - WEEK * (SITE_HISTORY_WEEKS + 1),
            movement.occurred_at < end,
        )
        .group_by(movement.site_id, week_index)
    ):
        weekly[site][int(index)] = Decimal(liters)
    first_issue = dict(
        auth.db.execute(
            select(movement.site_id, func.min(movement.occurred_at))
            .where(movement.tenant_id == auth.tenant_id, scope, _issued(), movement.occurred_at < end)
            .group_by(movement.site_id)
        ).all()
    )
    tanks = _tank_rows(auth, site_id)
    available: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    tank_count: dict[uuid.UUID, int] = defaultdict(int)
    for tank in tanks:
        available[tank["site_id"]] += tank["available_liters"]
        tank_count[tank["site_id"]] += 1

    per_site: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for row in vehicles:
        for site in row.sites:
            per_site[site]["with_fills"] += 1
        # Un engin ravitaillé sur plusieurs sites n'est compté évalué qu'une fois : sur son site d'affectation
        # s'il y a été ravitaillé, sinon sur le premier site de la liste.
        home = per_site[row.site_id if row.site_id in row.sites else min(row.sites, key=str)]
        home["assessed"] += row.intervals_assessed > 0
        home["deviation"] += row.deviation_count > 0
        home["insufficient"] += row.intervals_in_period > 0 and row.intervals_assessed == 0

    site_ids = set(distributed) | set(tank_count) | set(per_site) | set(weekly)
    if not site_ids:
        return []
    sites = auth.db.execute(
        select(Site.site_id, Site.code, Site.name).where(
            Site.tenant_id == auth.tenant_id, Site.site_id.in_(site_ids)
        )
    ).all()
    output = []
    for site, code, name in sorted(sites, key=lambda item: (item.code, str(item.site_id))):
        weeks = weekly.get(site, {})
        first = first_issue.get(site)
        history: list[Decimal] = []
        if first is not None:
            first_day = datetime.combine(first.date(), time(), tzinfo=first.tzinfo)
            history = [
                weeks.get(index, ZERO)
                for index in range(1, SITE_HISTORY_WEEKS + 1)
                if end - WEEK * (index + 1) >= first_day
            ]
        counts = per_site.get(site, {})
        output.append(
            {
                "site_id": site,
                "site_code": code,
                "site_name": name,
                "distributed_liters": Decimal(distributed.get(site) or ZERO).quantize(LITERS),
                "vehicles_with_fills": counts.get("with_fills", 0),
                "vehicles_assessed": counts.get("assessed", 0),
                "vehicles_with_deviation": counts.get("deviation", 0),
                "vehicles_insufficient_history": counts.get("insufficient", 0),
                "tank_count": tank_count.get(site, 0),
                "available_liters": available[site].quantize(LITERS),
                "weekly": robust_check(weeks.get(0, ZERO).quantize(LITERS), history, SITE_MIN_WEEKS),
            }
        )
    return output


# --- Cuves : stock, prévision évaluée, réapprovisionnement --------------------------------------------------


def _tank_rows(auth: Authorized, site_id: uuid.UUID | None) -> list[dict[str, Any]]:
    """Cuves de la portée avec solde, réservations et stock disponible (mêmes règles que /fuel/tanks)."""
    tanks = auth.db.execute(
        select(FuelTank)
        .where(FuelTank.tenant_id == auth.tenant_id, _site_condition(FuelTank.site_id, auth, site_id))
        .order_by(FuelTank.site_id, FuelTank.code, FuelTank.fuel_tank_id)
    ).scalars()
    rows = {tank.fuel_tank_id: {"tank": tank, "site_id": tank.site_id} for tank in tanks}
    if not rows:
        return []
    movement = FuelStockMovement
    signed = case(
        (movement.movement_type.in_(("RECEIPT", "STOCKTAKE_IN", "PURCHASE_RECEIPT")), movement.liters),
        else_=-movement.liters,
    )
    balances: dict[uuid.UUID, Decimal] = dict(
        auth.db.execute(
            select(movement.fuel_tank_id, func.sum(signed))
            .where(movement.tenant_id == auth.tenant_id, movement.fuel_tank_id.in_(rows))
            .group_by(movement.fuel_tank_id)
        ).all()
    )
    reserved: dict[uuid.UUID, Decimal] = dict(
        auth.db.execute(
            select(FuelIssue.fuel_tank_id, func.sum(FuelIssue.liters))
            .outerjoin(
                FuelIssueDecision,
                (FuelIssueDecision.tenant_id == FuelIssue.tenant_id)
                & (FuelIssueDecision.fuel_issue_id == FuelIssue.fuel_issue_id),
            )
            .where(
                FuelIssue.tenant_id == auth.tenant_id,
                FuelIssue.fuel_tank_id.in_(rows),
                FuelIssueDecision.fuel_issue_decision_id.is_(None),
            )
            .group_by(FuelIssue.fuel_tank_id)
        ).all()
    )
    for tank_id, row in rows.items():
        balance, pending = balances.get(tank_id) or ZERO, reserved.get(tank_id) or ZERO
        row["available_liters"] = Decimal(balance) - Decimal(pending)
    return list(rows.values())


def _incoming(auth: Authorized, tank_ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    """Reste à livrer des commandes approuvées, par cuve."""
    received = (
        select(
            FuelPurchaseReceipt.fuel_purchase_order_id.label("order_id"),
            func.sum(FuelPurchaseReceipt.liters).label("liters"),
        )
        .where(FuelPurchaseReceipt.tenant_id == auth.tenant_id)
        .group_by(FuelPurchaseReceipt.fuel_purchase_order_id)
        .subquery()
    )
    order = FuelPurchaseOrder
    remaining = order.quantity_liters - func.coalesce(received.c.liters, ZERO)
    rows = auth.db.execute(
        select(order.fuel_tank_id, func.sum(remaining))
        .join(
            FuelPurchaseDecision,
            (FuelPurchaseDecision.tenant_id == order.tenant_id)
            & (FuelPurchaseDecision.fuel_purchase_order_id == order.fuel_purchase_order_id),
        )
        .outerjoin(received, received.c.order_id == order.fuel_purchase_order_id)
        .where(
            order.tenant_id == auth.tenant_id,
            order.fuel_tank_id.in_(tank_ids),
            FuelPurchaseDecision.decision == "APPROVED",
            remaining > ZERO,
        )
        .group_by(order.fuel_tank_id)
    )
    return {tank_id: Decimal(liters) for tank_id, liters in rows}


def _tanks(
    auth: Authorized, site_id: uuid.UUID | None, now: datetime, lead_time_days: int
) -> list[dict[str, Any]]:
    rows = _tank_rows(auth, site_id)
    if not rows:
        return []
    tank_ids = [row["tank"].fuel_tank_id for row in rows]
    movement = FuelStockMovement
    today = now.date()  # `now` est en UTC
    window_start = today - timedelta(days=TRAIN_DAYS + TEST_DAYS * MAX_FOLDS)
    day = cast(func.timezone("UTC", movement.occurred_at), Date)
    daily: dict[uuid.UUID, dict[date, Decimal]] = defaultdict(dict)
    for tank_id, bucket, liters in auth.db.execute(
        select(movement.fuel_tank_id, day, func.sum(movement.liters))
        .where(
            movement.tenant_id == auth.tenant_id,
            movement.fuel_tank_id.in_(tank_ids),
            _issued(),
            day >= window_start,
            day < today,
        )
        .group_by(movement.fuel_tank_id, day)
    ):
        daily[tank_id][bucket] = Decimal(liters)
    first_movement = dict(
        auth.db.execute(
            select(movement.fuel_tank_id, func.min(day))
            .where(movement.tenant_id == auth.tenant_id, movement.fuel_tank_id.in_(tank_ids))
            .group_by(movement.fuel_tank_id)
        ).all()
    )
    purchases = evaluate(auth.principal, "fuel.purchase.read")
    incoming = _incoming(auth, tank_ids)
    output = []
    for row in rows:
        tank = row["tank"]
        visible_incoming = (
            incoming.get(tank.fuel_tank_id, ZERO)
            if purchases is not None and purchases.covers_site(tank.site_id)
            else None
        )
        output.append(
            _tank_forecast(
                tank,
                row["available_liters"],
                daily.get(tank.fuel_tank_id, {}),
                first_movement.get(tank.fuel_tank_id),
                today,
                lead_time_days,
                visible_incoming,
            )
        )
    return output


def _total(series: dict[date, Decimal], first: date, days: int) -> Decimal:
    return sum((series.get(first + timedelta(days=offset), ZERO) for offset in range(days)), ZERO)


def forecast(series: dict[date, Decimal], first_day: date | None, today: date) -> dict[str, Any]:
    """Moyenne journalière évaluée par validation temporelle ; « données insuffisantes » sinon.

    Chaque essai apprend la moyenne sur 28 jours et la compare aux 7 jours qui suivent ; les essais
    remontent semaine par semaine (4 au plus, 2 au moins), sans jamais utiliser de jour postérieur au test.
    """
    history_days = (today - first_day).days if first_day is not None else 0
    folds: list[dict[str, Any]] = []
    for back in range(MAX_FOLDS, 0, -1):
        test_start = today - timedelta(days=TEST_DAYS * back)
        train_start = test_start - timedelta(days=TRAIN_DAYS)
        if first_day is None or train_start < first_day:
            continue
        predicted = _total(series, train_start, TRAIN_DAYS) / TRAIN_DAYS * TEST_DAYS
        folds.append(
            {
                "test_start": test_start,
                "test_end": test_start + timedelta(days=TEST_DAYS - 1),
                "predicted_liters": predicted.quantize(LITERS),
                "actual_liters": _total(series, test_start, TEST_DAYS).quantize(LITERS),
            }
        )
    result: dict[str, Any] = {
        "history_days": history_days,
        "minimum_history_days": MIN_HISTORY_DAYS,
        "folds": folds,
        "daily_mean_liters": None,
        "daily_low_liters": None,
        "daily_high_liters": None,
        "error_share": None,
        "high_error": False,
    }
    if len(folds) < MIN_FOLDS:
        return {**result, "status": "INSUFFICIENT_DATA"}
    actual = sum((fold["actual_liters"] for fold in folds), ZERO)
    error = sum((abs(fold["predicted_liters"] - fold["actual_liters"]) for fold in folds), ZERO)
    share = (error / actual).quantize(SCORE) if actual > ZERO else (ZERO if error == ZERO else None)
    mean = _total(series, today - timedelta(days=TRAIN_DAYS), TRAIN_DAYS) / TRAIN_DAYS
    if mean == ZERO:
        return {**result, "status": "NO_RECENT_CONSUMPTION", "error_share": share}
    # Erreur non mesurable (aucune sortie pendant les tests) : bande de ±100 %.
    band = share if share is not None else Decimal(1)
    return {
        **result,
        "status": "AVAILABLE",
        "daily_mean_liters": mean.quantize(LITERS),
        "daily_low_liters": max(ZERO, mean * (1 - band)).quantize(LITERS),
        "daily_high_liters": (mean * (1 + band)).quantize(LITERS),
        "error_share": share,
        "high_error": share is None or share > HIGH_ERROR_SHARE,
    }


def replenishment(
    *,
    status: str,
    available: Decimal,
    capacity: Decimal,
    safety: Decimal,
    incoming: Decimal | None,
    mean: Decimal | None,
    high: Decimal | None,
    lead_time_days: int,
) -> dict[str, Any]:
    """Point de commande = stock de sécurité + consommation haute pendant le délai ; suggestion seulement."""
    result: dict[str, Any] = {
        "status": "NOT_COMPUTED",
        "lead_time_days": lead_time_days,
        "safety_stock_liters": safety,
        "incoming_liters": incoming,
        "stock_position_liters": None,
        "lead_time_demand_liters": None,
        "reorder_point_liters": None,
        "suggested_liters": None,
        "days_until_reorder_point": None,
    }
    if status != "AVAILABLE" or mean is None or high is None:
        return result
    position = available + (incoming or ZERO)
    demand = high * lead_time_days
    reorder_point = safety + demand
    result.update(
        stock_position_liters=position.quantize(LITERS),
        lead_time_demand_liters=demand.quantize(LITERS),
        reorder_point_liters=reorder_point.quantize(LITERS),
    )
    if position <= reorder_point:
        # Volume qui remplirait la cuve à la livraison, avec la consommation moyenne pendant le délai.
        expected_at_delivery = max(ZERO, position - mean * lead_time_days)
        suggested = min(capacity, max(ZERO, capacity - expected_at_delivery))
        result.update(
            status="REORDER_SUGGESTED", suggested_liters=suggested.quantize(Decimal(1), ROUND_FLOOR)
        )
    else:
        margin = ((position - reorder_point) / mean).quantize(DAYS)
        result.update(status="NOT_NEEDED", days_until_reorder_point=margin)
    return result


def _cover(available: Decimal, daily: Decimal | None) -> Decimal | None:
    if daily is None or daily <= ZERO:
        return None
    return max(ZERO, available / daily).quantize(DAYS)


def _tank_forecast(
    tank: FuelTank,
    available: Decimal,
    series: dict[date, Decimal],
    first_day: date | None,
    today: date,
    lead_time_days: int,
    incoming: Decimal | None,
) -> dict[str, Any]:
    estimate = forecast(series, first_day, today)
    mean, low, high = (estimate[f"daily_{name}_liters"] for name in ("mean", "low", "high"))

    def after_horizon(daily: Decimal | None) -> Decimal | None:
        return None if daily is None else (available - daily * TEST_DAYS).quantize(LITERS)

    return {
        "fuel_tank_id": tank.fuel_tank_id,
        "site_id": tank.site_id,
        "tank_code": tank.code,
        "fuel_type": tank.fuel_type,
        "capacity_liters": tank.capacity_liters,
        "available_liters": available.quantize(LITERS),
        **estimate,
        "horizon_days": TEST_DAYS,
        "projected_stock_liters": after_horizon(mean),
        "projected_stock_low_liters": after_horizon(high),
        "projected_stock_high_liters": after_horizon(low),
        "days_of_cover": _cover(available, mean),
        "days_of_cover_low": _cover(available, high),
        "days_of_cover_high": _cover(available, low),
        "replenishment": replenishment(
            status=estimate["status"],
            available=available,
            capacity=tank.capacity_liters,
            safety=tank.low_stock_threshold_liters or ZERO,
            incoming=incoming,
            mean=mean,
            high=high,
            lead_time_days=lead_time_days,
        ),
    }
