"""Suite donnée aux écarts de consommation : classement motivé par une personne, en ajout seul (0109).

Classer un écart ne corrige aucun relevé, n'ouvre aucun ordre de travail et n'accuse personne.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.audit.contracts import record
from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import Page, Pagination, StrictModel
from app.fleet.models import Vehicle
from app.fuel.consumption import approved_issues, intervals_of, latest_reviews
from app.fuel.models import FuelConsumptionReview, FuelIssue
from app.fuel.schemas import ConsumptionOutcome, MeterKind
from app.identity.contracts import display_names

router = APIRouter(tags=["carburant"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("fuel.anomaly.read"))]
Manage = Annotated[Authorized, Depends(Require("fuel.anomaly.manage"))]


class ConsumptionReviewCreate(StrictModel):
    meter_kind: MeterKind
    outcome: ConsumptionOutcome
    comment: str = Field(min_length=10, max_length=2000)
    # Vérification que l'auteur avait sous les yeux : refuse d'écraser celle d'un collègue.
    current_review_id: uuid.UUID | None = None


class ConsumptionReviewEntry(BaseModel):
    fuel_consumption_review_id: uuid.UUID
    meter_kind: MeterKind
    outcome: ConsumptionOutcome
    comment: str
    # Valeurs vues au moment de la vérification.
    rate: Decimal
    comparison_rate: Decimal
    excess_liters: Decimal
    actor_user_id: uuid.UUID
    actor_name: str | None
    reviewed_at: datetime


def _entries(auth: Authorized, rows: list[FuelConsumptionReview]) -> list[ConsumptionReviewEntry]:
    names = display_names(auth.db, {row.actor_user_id for row in rows})
    return [
        ConsumptionReviewEntry(
            fuel_consumption_review_id=row.fuel_consumption_review_id,
            meter_kind=row.meter_kind,
            outcome=row.outcome,
            comment=row.comment,
            rate=row.rate,
            comparison_rate=row.comparison_rate,
            excess_liters=row.excess_liters,
            actor_user_id=row.actor_user_id,
            actor_name=names.get(row.actor_user_id),
            reviewed_at=row.reviewed_at,
        )
        for row in rows
    ]


def _issue(auth: Authorized, fuel_issue_id: uuid.UUID) -> FuelIssue:
    """Même portée que la liste des écarts : sites du ravitaillement ET de l'engin."""
    found = auth.db.execute(
        select(FuelIssue, Vehicle.site_id)
        .join(
            Vehicle, (Vehicle.tenant_id == FuelIssue.tenant_id) & (Vehicle.vehicle_id == FuelIssue.vehicle_id)
        )
        .where(FuelIssue.tenant_id == auth.tenant_id, FuelIssue.fuel_issue_id == fuel_issue_id)
    ).first()
    if found is None or not (auth.scope.covers_site(found[0].site_id) and auth.scope.covers_site(found[1])):
        raise AppError("NOT_FOUND")
    issue: FuelIssue = found[0]
    return issue


@router.post(
    "/fuel/issues/{fuel_issue_id}/consumption-reviews",
    response_model=ConsumptionReviewEntry,
    status_code=status.HTTP_201_CREATED,
)
def record_consumption_review(
    fuel_issue_id: uuid.UUID, body: ConsumptionReviewCreate, auth: Manage
) -> ConsumptionReviewEntry:
    """Classe l'écart de la période terminée par ce ravitaillement ; refusé si ce n'est pas un écart."""
    issue = _issue(auth, fuel_issue_id)
    comment = body.comment.strip()
    if len(comment) < 10:
        raise AppError("VALIDATION_ERROR", details=[{"field": "comment", "type": "string_too_short"}])
    auth.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"fuel_consumption_review:{fuel_issue_id}:{body.meter_kind}"},
    )
    issues = auth.db.execute(approved_issues(auth).where(FuelIssue.vehicle_id == issue.vehicle_id)).all()
    gap = next(
        (i for i in intervals_of(issues, body.meter_kind) if i.end.fuel_issue_id == fuel_issue_id), None
    )
    if gap is None or not gap.is_anomaly:
        raise AppError("CONFLICT")
    current = latest_reviews(auth, [fuel_issue_id]).get((fuel_issue_id, body.meter_kind))
    if (current.fuel_consumption_review_id if current else None) != body.current_review_id:
        raise AppError("CONFLICT")
    review = FuelConsumptionReview(
        tenant_id=auth.tenant_id,
        fuel_issue_id=fuel_issue_id,
        meter_kind=body.meter_kind,
        rate=gap.rate,
        comparison_rate=gap.comparison_rate,
        excess_liters=gap.excess_liters,
        outcome=body.outcome,
        comment=comment,
        actor_user_id=auth.user_id,
    )
    auth.db.add(review)
    auth.db.flush()
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="fuel.consumption.review",
        entity_type="fuel",
        entity_id=fuel_issue_id,
        site_id=issue.site_id,
        reason=comment,
        before={"outcome": current.outcome if current else None},
        after={"outcome": body.outcome},
        changed_fields=("outcome",),
    )
    output = _entries(auth, [review])[0]
    auth.db.commit()
    return output


@router.get("/fuel/issues/{fuel_issue_id}/consumption-reviews", response_model=Page[ConsumptionReviewEntry])
def list_consumption_reviews(
    fuel_issue_id: uuid.UUID, auth: Read, page: Pagination, meter_kind: MeterKind | None = None
) -> Page[ConsumptionReviewEntry]:
    _issue(auth, fuel_issue_id)
    item = FuelConsumptionReview
    conditions = [item.tenant_id == auth.tenant_id, item.fuel_issue_id == fuel_issue_id]
    if meter_kind is not None:
        conditions.append(item.meter_kind == meter_kind)
    total = auth.db.scalar(select(func.count()).select_from(item).where(*conditions)) or 0
    rows = auth.db.scalars(
        select(item)
        .where(*conditions)
        .order_by(item.reviewed_at.desc(), item.fuel_consumption_review_id.desc())
        .offset(page.offset)
        .limit(page.page_size)
    ).all()
    return Page(items=_entries(auth, list(rows)), page=page.page, page_size=page.page_size, total=total)
