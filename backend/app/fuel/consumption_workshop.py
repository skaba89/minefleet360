"""Transmission d'un écart de consommation à l'atelier : contrôles côté carburant, lien vers l'OT.

La demande passe par la création habituelle d'un ordre de travail (`POST /work-orders`) : mêmes droits, mêmes
règles, même audit. Rien n'est créé sans une personne, et sans un classement « contrôle mécanique à faire ».
"""

import uuid

from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.fleet.models import Vehicle
from app.fuel.consumption import current_gap, gap_orders, latest_reviews, lock_gap, review_outdated
from app.fuel.models import FuelConsumptionWorkOrder, FuelIssue
from app.fuel.schemas import FuelGapRef


def check_gap(auth: Authorized, gap: FuelGapRef, vehicle_id: uuid.UUID, terminal: frozenset[str]) -> None:
    """Verrouille l'écart et refuse une demande hors portée, sans classement à jour, ou déjà en cours."""
    fuel = evaluate(auth.principal, "fuel.stock.read")
    found = auth.db.execute(
        select(FuelIssue.site_id, Vehicle.site_id)
        .join(
            Vehicle, (Vehicle.tenant_id == FuelIssue.tenant_id) & (Vehicle.vehicle_id == FuelIssue.vehicle_id)
        )
        .where(
            FuelIssue.tenant_id == auth.tenant_id,
            FuelIssue.fuel_issue_id == gap.fuel_issue_id,
            FuelIssue.vehicle_id == vehicle_id,
        )
    ).first()
    if fuel is None or found is None or not all(fuel.covers_site(site) for site in found):
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "fuel_gap"}])
    lock_gap(auth, gap.fuel_issue_id, gap.meter_kind)
    key = (gap.fuel_issue_id, gap.meter_kind)
    review = latest_reviews(auth, [gap.fuel_issue_id]).get(key)
    interval = current_gap(auth, vehicle_id, gap.fuel_issue_id, gap.meter_kind)
    if interval is None or review is None or review.outcome != "MECHANICAL_CHECK":
        raise AppError("CONFLICT")
    if review_outdated(review, interval.rate, interval.comparison_rate, interval.excess_liters):
        raise AppError("CONFLICT")
    order = gap_orders(auth, [gap.fuel_issue_id]).get(key)
    if order is not None and order.status not in terminal:
        raise AppError("CONFLICT")


def link_gap(auth: Authorized, gap: FuelGapRef, work_order_id: uuid.UUID) -> None:
    auth.db.add(
        FuelConsumptionWorkOrder(
            work_order_id=work_order_id,
            tenant_id=auth.tenant_id,
            fuel_issue_id=gap.fuel_issue_id,
            meter_kind=gap.meter_kind,
        )
    )
