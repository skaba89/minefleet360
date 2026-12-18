"""Calcul de la consommation entre pleins complets confirmés.

Une seule règle pour la fiche d'un engin et pour l'examen de la flotte : chaque période est comparée à la
médiane des périodes précédentes du MÊME engin (même site, même carburant, même compteur).
"""

import uuid
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from itertools import groupby
from statistics import median
from typing import Any, cast

from sqlalchemy import Select, and_, exists, func, or_, select, text

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.core.http import PageParams
from app.fleet.models import Vehicle
from app.fuel.models import (
    FuelConsumptionReview,
    FuelConsumptionWorkOrder,
    FuelIssue,
    FuelIssueDecision,
    FuelTank,
)
from app.fuel.schemas import ConsumptionDirection, MeterKind
from app.maintenance.models import WorkOrder
from app.organization.contracts import site_in_scope

ZERO = Decimal("0")
ONE_HUNDRED = Decimal("100")
RATE_PRECISION = Decimal("0.001")
# Écart signalé au-delà de 1,5 fois la référence, ou en dessous de la référence divisée par 1,5.
ANOMALY_MULTIPLIER = Decimal("1.5")
BASELINE_INTERVALS = 5
MINIMUM_COMPARISONS = 3
METERS: tuple[MeterKind, ...] = ("ODOMETER", "HOUR_METER")
# Période jugée courte : sous cette part de la progression médiane des périodes de comparaison.
SHORT_SHARE = Decimal("0.5")
# Période jugée longue : compteur à vérifier, ou plein non enregistré entre les deux.
LONG_SHARE = Decimal("2")
# Pleins complets relus avant la période examinée. La référence en demande 6 ; la marge couvre les pleins
# sans progression du compteur et le décompte des écarts consécutifs.
HISTORY_FULL_TANKS = 20
# Consommations antérieures gardées sur chaque période pour l'analyse statistique (fuel/analysis.py).
PREVIOUS_RATES_KEPT = 12


@dataclass(frozen=True)
class Interval:
    """Période entre deux pleins complets ; `end` porte le second plein (site, carburant, identifiant)."""

    kind: MeterKind
    start: Any
    end: Any
    meter_delta: Decimal
    liters: Decimal
    rate: Decimal
    comparison_rate: Decimal | None
    comparison_count: int
    comparison_delta: Decimal | None
    fill_count: int
    unmetered_fill_count: int
    # Consommations des périodes antérieures comparables (même site, carburant, compteur), au plus 12.
    previous_rates: tuple[Decimal, ...] = ()

    @property
    def direction(self) -> ConsumptionDirection | None:
        if self.comparison_rate is None:
            return None
        if self.rate > self.comparison_rate * ANOMALY_MULTIPLIER:
            return "HIGH"
        return "LOW" if self.rate * ANOMALY_MULTIPLIER < self.comparison_rate else None

    @property
    def is_anomaly(self) -> bool:
        return self.direction is not None

    @property
    def excess_liters(self) -> Decimal | None:
        """Litres servis moins ce que donnerait la référence sur la même progression ; négatif si trop bas."""
        if self.comparison_rate is None:
            return None
        return (self.liters - liters_for(self.kind, self.comparison_rate, self.meter_delta)).quantize(
            RATE_PRECISION
        )


def liters_for(kind: MeterKind, rate: Decimal, delta: Decimal) -> Decimal:
    return rate * delta / ONE_HUNDRED if kind == "ODOMETER" else rate * delta


def approved_issues(auth: Authorized) -> Select[Any]:
    """Sorties approuvées du tenant, dans l'ordre chronologique de chaque engin."""
    statement = (
        select(
            FuelIssue.vehicle_id,
            FuelIssue.fuel_issue_id,
            FuelIssue.site_id,
            FuelIssue.liters,
            FuelIssue.meter_kind,
            FuelIssue.meter_value,
            FuelIssue.full_tank,
            FuelIssue.requested_at,
            FuelTank.fuel_type,
        )
        .join(
            FuelTank,
            (FuelTank.tenant_id == FuelIssue.tenant_id) & (FuelTank.fuel_tank_id == FuelIssue.fuel_tank_id),
        )
        .join(
            FuelIssueDecision,
            (FuelIssueDecision.tenant_id == FuelIssue.tenant_id)
            & (FuelIssueDecision.fuel_issue_id == FuelIssue.fuel_issue_id),
        )
        .where(FuelIssue.tenant_id == auth.tenant_id, FuelIssueDecision.decision == "APPROVED")
        .order_by(FuelIssue.vehicle_id, FuelIssue.requested_at, FuelIssue.fuel_issue_id)
    )
    return cast("Select[Any]", statement)


def intervals_of(issues: Iterable[Any], kind: MeterKind) -> Iterator[Interval]:
    """Périodes exploitables d'un engin pour un compteur, à partir de TOUTES ses sorties approuvées."""
    previous_full: Any = None
    active_context: tuple[uuid.UUID, str] | None = None
    liters, fills, unmetered = ZERO, 0, 0
    prior: list[tuple[Decimal, Decimal]] = []  # (consommation, progression du compteur)
    for issue in issues:
        if issue.meter_kind not in (None, kind):
            previous_full, liters, fills, unmetered, prior = None, ZERO, 0, 0, []
            continue
        context = (issue.site_id, issue.fuel_type)
        if context != active_context:
            previous_full, liters, fills, unmetered, prior = None, ZERO, 0, 0, []
            active_context = context
        if issue.meter_kind is None:
            if previous_full is not None:
                liters, fills, unmetered = liters + issue.liters, fills + 1, unmetered + 1
            continue
        if previous_full is None:
            if issue.full_tank:
                previous_full = issue
            continue

        liters, fills = liters + issue.liters, fills + 1
        if not issue.full_tank:
            continue

        delta = (issue.meter_value or ZERO) - (previous_full.meter_value or ZERO)
        if delta > ZERO and liters > ZERO:
            rate = (liters * ONE_HUNDRED / delta if kind == "ODOMETER" else liters / delta).quantize(
                RATE_PRECISION
            )
            compared = prior[-BASELINE_INTERVALS:]
            enough = len(compared) >= MINIMUM_COMPARISONS
            yield Interval(
                kind=kind,
                start=previous_full,
                end=issue,
                meter_delta=delta,
                liters=liters,
                rate=rate,
                comparison_rate=Decimal(median(r for r, _ in compared)).quantize(RATE_PRECISION)
                if enough
                else None,
                comparison_count=len(compared),
                comparison_delta=Decimal(median(d for _, d in compared)) if enough else None,
                fill_count=fills,
                unmetered_fill_count=unmetered,
                previous_rates=tuple(r for r, _ in prior[-PREVIOUS_RATES_KEPT:]),
            )
            prior.append((rate, delta))
        previous_full = issue
        liters, fills, unmetered = ZERO, 0, 0


def interval_output(interval: Interval, vehicle_id: uuid.UUID, fleet_number: str) -> dict[str, Any]:
    start, end = interval.start, interval.end
    return {
        "fuel_issue_id": end.fuel_issue_id,
        "vehicle_id": vehicle_id,
        "vehicle_fleet_number": fleet_number,
        "site_id": end.site_id,
        "fuel_type": end.fuel_type,
        "meter_kind": interval.kind,
        "interval_start_at": start.requested_at,
        "interval_end_at": end.requested_at,
        "start_meter_value": start.meter_value or ZERO,
        "end_meter_value": end.meter_value or ZERO,
        "meter_delta": interval.meter_delta,
        "fuel_liters": interval.liters,
        "rate_liters_per_unit": interval.rate,
        "comparison_median_rate": interval.comparison_rate,
        "comparison_interval_count": interval.comparison_count,
        "is_anomaly": interval.is_anomaly,
        "direction": interval.direction,
    }


def vehicle_consumption(
    auth: Authorized,
    vehicle_id: uuid.UUID,
    page: PageParams,
    *,
    meter_kind: str | None,
) -> tuple[list[dict[str, object]], int]:
    vehicle = auth.db.scalar(
        select(Vehicle).where(Vehicle.tenant_id == auth.tenant_id, Vehicle.vehicle_id == vehicle_id)
    )
    if vehicle is None or not auth.scope.covers_site(vehicle.site_id):
        raise AppError("NOT_FOUND")
    issues = auth.db.execute(approved_issues(auth).where(FuelIssue.vehicle_id == vehicle_id)).all()
    intervals = [
        interval_output(interval, vehicle.vehicle_id, vehicle.fleet_number)
        for kind in METERS
        if meter_kind in (None, kind)
        for interval in intervals_of(issues, kind)
        if auth.scope.covers_site(interval.end.site_id)
    ]
    intervals.sort(key=lambda row: (row["interval_end_at"], row["fuel_issue_id"]), reverse=True)
    return intervals[page.offset : page.offset + page.page_size], len(intervals)


def consumption_review(
    auth: Authorized,
    page: PageParams,
    *,
    site_id: uuid.UUID | None,
    days: int,
    include_reviewed: bool = False,
    direction: ConsumptionDirection | None = None,
) -> dict[str, Any]:
    """Écarts de consommation de la flotte terminés dans la période, et ce qui n'a pas pu être évalué.

    Les derniers pleins antérieurs à la période sont relus : un écart a ainsi la même référence que sur la
    fiche de l'engin, sans recharger des années d'historique. Un écart est une observation à vérifier par
    une personne, jamais une preuve de fraude.
    """
    if site_id is not None and site_in_scope(auth.db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    now = auth.clock.now()
    since: datetime = now - timedelta(days=days)

    def in_scope(site: uuid.UUID) -> bool:
        return site == site_id if site_id is not None else auth.scope.covers_site(site)

    recent, decision = FuelIssue.__table__.alias("recent"), FuelIssueDecision
    conditions = [
        recent.c.tenant_id == auth.tenant_id,
        recent.c.vehicle_id == Vehicle.vehicle_id,
        recent.c.requested_at > since,
        recent.c.requested_at <= now,
        exists().where(
            and_(
                decision.tenant_id == recent.c.tenant_id,
                decision.fuel_issue_id == recent.c.fuel_issue_id,
                decision.decision == "APPROVED",
            )
        ),
    ]
    vehicles = select(Vehicle.vehicle_id, Vehicle.fleet_number).where(Vehicle.tenant_id == auth.tenant_id)
    if site_id is not None:
        conditions.append(recent.c.site_id == site_id)
    if not auth.scope.tenant_wide:
        conditions.append(recent.c.site_id.in_(auth.scope.site_ids))
        # Même portée que la fiche de consommation : l'engin doit être sur un site de l'utilisateur.
        vehicles = vehicles.where(Vehicle.site_id.in_(auth.scope.site_ids))
    fleet = dict(auth.db.execute(vehicles.where(exists().where(*conditions))).tuples().all())

    flagged: list[dict[str, Any]] = []
    assessed, insufficient = 0, 0
    rows = auth.db.execute(recent_approved_issues(auth, list(fleet), since)) if fleet else ()
    for vehicle_id, group in groupby(rows, key=lambda row: row.vehicle_id):
        issues = list(group)
        found, compared = False, False
        for kind in METERS:
            streak, previous = 0, None
            for interval in intervals_of(issues, kind):
                # Périodes consécutives dans le même sens.
                streak = (streak if interval.direction == previous else 0) + 1 if interval.is_anomaly else 0
                previous = interval.direction
                if not (since < interval.end.requested_at <= now and in_scope(interval.end.site_id)):
                    continue
                found = True
                compared = compared or interval.comparison_rate is not None
                if interval.is_anomaly and direction in (None, interval.direction):
                    flagged.append(_flag(interval, vehicle_id, fleet[vehicle_id], streak))
        assessed += compared
        insufficient += found and not compared
    flagged_ids = [row["fuel_issue_id"] for row in flagged]
    reviews, orders = latest_reviews(auth, flagged_ids), gap_orders(auth, flagged_ids)
    workshop = evaluate(auth.principal, "maintenance.work_order.read")
    pending = []
    for row in flagged:
        key = (row["fuel_issue_id"], row["meter_kind"])
        order = orders.get(key)
        row["review"] = _review_output(row, reviews.get(key))
        visible = order is not None and workshop is not None and workshop.covers_site(order.site_id)
        row["work_order"] = order and {
            "linked_at": order.linked_at,
            "work_order_id": order.work_order_id if visible else None,
            "number": order.number if visible else None,
            "status": order.status if visible else None,
        }
        if _needs_action(row["review"], order):
            pending.append(row)
    reviewed_count = len(flagged) - len(pending)
    if not include_reviewed:
        flagged = pending
    flagged.sort(key=lambda row: (-abs(row["excess_liters"]), row["interval_end_at"], row["fuel_issue_id"]))
    return {
        "items": flagged[page.offset : page.offset + page.page_size],
        "total": len(flagged),
        "page": page.page,
        "page_size": page.page_size,
        "period_start_at": since,
        "period_end_at": now,
        "reviewed_count": reviewed_count,
        "vehicles_assessed": assessed,
        "vehicles_insufficient_history": insufficient,
        "vehicles_without_interval": len(fleet) - assessed - insufficient,
    }


def latest_reviews(
    auth: Authorized, fuel_issue_ids: list[uuid.UUID]
) -> dict[tuple[uuid.UUID, str], FuelConsumptionReview]:
    """Dernière vérification de chaque écart, par ravitaillement final et compteur."""
    if not fuel_issue_ids:
        return {}
    item = FuelConsumptionReview
    rows = auth.db.scalars(
        select(item)
        .where(item.tenant_id == auth.tenant_id, item.fuel_issue_id.in_(fuel_issue_ids))
        .distinct(item.fuel_issue_id, item.meter_kind)
        .order_by(
            item.fuel_issue_id,
            item.meter_kind,
            item.reviewed_at.desc(),
            item.fuel_consumption_review_id.desc(),
        )
    )
    return {(row.fuel_issue_id, row.meter_kind): row for row in rows}


def gap_orders(auth: Authorized, fuel_issue_ids: list[uuid.UUID]) -> dict[tuple[uuid.UUID, str], Any]:
    """Dernier ordre de travail demandé pour chaque écart, par ravitaillement final et compteur."""
    if not fuel_issue_ids:
        return {}
    link = FuelConsumptionWorkOrder
    rows = auth.db.execute(
        select(
            link.fuel_issue_id,
            link.meter_kind,
            link.linked_at,
            WorkOrder.work_order_id,
            WorkOrder.number,
            WorkOrder.status,
            WorkOrder.site_id,
        )
        .join(
            WorkOrder,
            (WorkOrder.tenant_id == link.tenant_id) & (WorkOrder.work_order_id == link.work_order_id),
        )
        .where(link.tenant_id == auth.tenant_id, link.fuel_issue_id.in_(fuel_issue_ids))
        .distinct(link.fuel_issue_id, link.meter_kind)
        .order_by(link.fuel_issue_id, link.meter_kind, link.linked_at.desc(), link.work_order_id.desc())
    )
    return {(row.fuel_issue_id, row.meter_kind): row for row in rows}


def _needs_action(review: dict[str, Any] | None, order: Any) -> bool:
    """À vérifier, ou contrôle mécanique demandé que l'atelier n'a pas reçu, ou qu'il a écarté."""
    if review is None or review["outdated"]:
        return True
    if review["outcome"] != "MECHANICAL_CHECK":
        return False
    return (
        order is None or order.linked_at < review["reviewed_at"] or order.status in ("REJECTED", "CANCELLED")
    )


def lock_gap(auth: Authorized, fuel_issue_id: uuid.UUID, meter_kind: MeterKind) -> None:
    """Sérialise classement et demande à l'atelier d'un même écart, jusqu'à la fin de la transaction."""
    auth.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"fuel_consumption_review:{fuel_issue_id}:{meter_kind}"},
    )


def current_gap(
    auth: Authorized, vehicle_id: uuid.UUID, fuel_issue_id: uuid.UUID, meter_kind: MeterKind
) -> Interval | None:
    """Écart terminé par ce ravitaillement selon le calcul actuel ; None si la période n'est pas un écart."""
    issues = auth.db.execute(approved_issues(auth).where(FuelIssue.vehicle_id == vehicle_id)).all()
    found = next((i for i in intervals_of(issues, meter_kind) if i.end.fuel_issue_id == fuel_issue_id), None)
    return found if found is not None and found.is_anomaly else None


def review_outdated(
    review: FuelConsumptionReview,
    rate: Decimal,
    comparison_rate: Decimal | None,
    excess_liters: Decimal | None,
) -> bool:
    """Le calcul a changé depuis la vérification."""
    return (review.rate, review.comparison_rate, review.excess_liters) != (
        rate,
        comparison_rate,
        excess_liters,
    )


def _review_output(gap: dict[str, Any], review: FuelConsumptionReview | None) -> dict[str, Any] | None:
    if review is None:
        return None
    return {
        "fuel_consumption_review_id": review.fuel_consumption_review_id,
        "outcome": review.outcome,
        "reviewed_at": review.reviewed_at,
        "outdated": review_outdated(
            review, gap["rate_liters_per_unit"], gap["comparison_median_rate"], gap["excess_liters"]
        ),
    }


def recent_approved_issues(auth: Authorized, vehicle_ids: list[uuid.UUID], since: datetime) -> Select[Any]:
    """Sorties approuvées depuis le 20e plein complet précédant `since` (toutes s'il y en a moins)."""
    ranked = (
        select(
            FuelIssue.vehicle_id,
            FuelIssue.requested_at,
            func.row_number()
            .over(partition_by=FuelIssue.vehicle_id, order_by=FuelIssue.requested_at.desc())
            .label("rank"),
        )
        .join(
            FuelIssueDecision,
            (FuelIssueDecision.tenant_id == FuelIssue.tenant_id)
            & (FuelIssueDecision.fuel_issue_id == FuelIssue.fuel_issue_id),
        )
        .where(
            FuelIssue.tenant_id == auth.tenant_id,
            FuelIssue.vehicle_id.in_(vehicle_ids),
            FuelIssue.full_tank,
            FuelIssue.requested_at <= since,
            FuelIssueDecision.decision == "APPROVED",
        )
        .subquery("ranked")
    )
    start = select(ranked).where(ranked.c.rank == HISTORY_FULL_TANKS).subquery("start")
    return (
        approved_issues(auth)
        .outerjoin(start, start.c.vehicle_id == FuelIssue.vehicle_id)
        .where(
            FuelIssue.vehicle_id.in_(vehicle_ids),
            or_(start.c.requested_at.is_(None), FuelIssue.requested_at >= start.c.requested_at),
        )
    )


def _flag(interval: Interval, vehicle_id: uuid.UUID, fleet_number: str, streak: int) -> dict[str, Any]:
    reference, usual = interval.comparison_rate, interval.comparison_delta
    assert reference is not None and usual is not None  # garanti par `is_anomaly`
    checks = []
    # Un ravitaillement de trop n'explique pas une consommation trop basse.
    if interval.unmetered_fill_count and interval.direction == "HIGH":
        checks.append("UNMETERED_FILL")
    if interval.meter_delta < usual * SHORT_SHARE:
        checks.append("SHORT_INTERVAL")
    if interval.meter_delta > usual * LONG_SHARE:
        checks.append("LONG_INTERVAL")
    if streak > 1:
        checks.append("REPEATED")
    return {
        **interval_output(interval, vehicle_id, fleet_number),
        "excess_liters": interval.excess_liters,
        "excess_percent": ((interval.rate / reference - 1) * ONE_HUNDRED).quantize(Decimal("0.1")),
        "usual_meter_delta": usual,
        "fill_count": interval.fill_count,
        "unmetered_fill_count": interval.unmetered_fill_count,
        "consecutive_count": streak,
        "checks": checks,
    }
