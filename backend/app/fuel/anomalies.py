"""Traitement des dossiers d'anomalie carburant, strictement limité au tenant et au site."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text

from app.audit.contracts import record
from app.authz.dependencies import Authorized, Require
from app.authz.holders import PermissionHolder, permission_holders
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import Page, Pagination, StrictModel
from app.fuel import service
from app.fuel.models import (
    FuelPump,
    FuelPumpAnomalyAssignment,
    FuelPumpAnomalyCase,
    FuelPumpAnomalyEvent,
    FuelPumpMeterReading,
)
from app.identity.contracts import display_names

router = APIRouter(tags=["carburant"], route_class=SecuredRoute)
MANAGE = "fuel.anomaly.manage"
Read = Annotated[Authorized, Depends(Require("fuel.anomaly.read"))]
Manage = Annotated[Authorized, Depends(Require(MANAGE))]
EventType = Literal["ACKNOWLEDGED", "JUSTIFIED", "CLOSED"]
AnomalyStatus = Literal["OPEN", "ACKNOWLEDGED", "JUSTIFIED", "CLOSED"]
QualificationReason = Literal[
    "LEGACY_UNQUALIFIED",
    "METER_VOLUME_EXCEEDS_APPROVED_ISSUES",
    "APPROVED_ISSUES_EXCEED_METER_VOLUME",
]


class AnomalyOpen(StrictModel):
    start_reading_id: uuid.UUID
    end_reading_id: uuid.UUID


class AnomalyEventCreate(StrictModel):
    event_type: EventType
    justification: str = Field(min_length=10, max_length=2000)


class AnomalyCaseOut(BaseModel):
    fuel_pump_anomaly_case_id: uuid.UUID
    fuel_pump_id: uuid.UUID
    site_id: uuid.UUID
    start_reading_id: uuid.UUID
    end_reading_id: uuid.UUID
    meter_delta_liters: Decimal | None
    approved_issue_liters: Decimal | None
    variance_liters: Decimal | None
    variance_percent: Decimal | None
    tolerance_liters: Decimal | None
    tolerance_percent: Decimal | None
    qualification_reason: QualificationReason
    created_by: uuid.UUID
    status: AnomalyStatus
    # Responsable en cours ; `null` tant que personne n'est désigné.
    assignment: "AnomalyAssignmentOut | None" = None


class AnomalyAssignmentCreate(StrictModel):
    assignee_user_id: uuid.UUID
    # Affectation que l'auteur avait sous les yeux : refuse d'écraser celle d'un collègue.
    current_assignment_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, min_length=10, max_length=2000)


class AnomalyAssignmentOut(BaseModel):
    fuel_pump_anomaly_assignment_id: uuid.UUID
    assignee_user_id: uuid.UUID
    assignee_name: str | None
    actor_user_id: uuid.UUID
    reason: str | None
    assigned_at: datetime


class AnomalyAssignees(BaseModel):
    items: list[PermissionHolder]


class AnomalyEventOut(BaseModel):
    fuel_pump_anomaly_event_id: uuid.UUID
    fuel_pump_anomaly_case_id: uuid.UUID
    event_type: EventType
    justification: str
    actor_user_id: uuid.UUID


def _assignments_out(
    auth: Authorized, rows: Sequence[FuelPumpAnomalyAssignment]
) -> list[AnomalyAssignmentOut]:
    names = display_names(auth.db, {row.assignee_user_id for row in rows})
    return [
        AnomalyAssignmentOut(
            fuel_pump_anomaly_assignment_id=row.fuel_pump_anomaly_assignment_id,
            assignee_user_id=row.assignee_user_id,
            assignee_name=names.get(row.assignee_user_id),
            actor_user_id=row.actor_user_id,
            reason=row.reason,
            assigned_at=row.assigned_at,
        )
        for row in rows
    ]


def _current_assignments(
    auth: Authorized, case_ids: list[uuid.UUID]
) -> dict[uuid.UUID, AnomalyAssignmentOut]:
    item = FuelPumpAnomalyAssignment
    rows = auth.db.scalars(
        select(item)
        .where(item.tenant_id == auth.tenant_id, item.fuel_pump_anomaly_case_id.in_(case_ids))
        .distinct(item.fuel_pump_anomaly_case_id)
        .order_by(
            item.fuel_pump_anomaly_case_id,
            item.assigned_at.desc(),
            item.fuel_pump_anomaly_assignment_id.desc(),
        )
    ).all()
    shown = _assignments_out(auth, rows)
    return {row.fuel_pump_anomaly_case_id: out for row, out in zip(rows, shown, strict=True)}


def _lock_case(auth: Authorized, case: FuelPumpAnomalyCase) -> str | None:
    """Verrou transactionnel sans UPDATE sur la table append-only ; renvoie la dernière étape relue."""
    auth.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:case_id, 0))"),
        {"case_id": str(case.fuel_pump_anomaly_case_id)},
    )
    return auth.db.scalar(
        select(FuelPumpAnomalyEvent.event_type)
        .where(
            FuelPumpAnomalyEvent.tenant_id == auth.tenant_id,
            FuelPumpAnomalyEvent.fuel_pump_anomaly_case_id == case.fuel_pump_anomaly_case_id,
        )
        .order_by(
            FuelPumpAnomalyEvent.occurred_at.desc(), FuelPumpAnomalyEvent.fuel_pump_anomaly_event_id.desc()
        )
        .limit(1)
    )


def _case_output(
    case: FuelPumpAnomalyCase,
    current_status: AnomalyStatus,
    assignment: AnomalyAssignmentOut | None = None,
) -> AnomalyCaseOut:
    return AnomalyCaseOut(
        fuel_pump_anomaly_case_id=case.fuel_pump_anomaly_case_id,
        fuel_pump_id=case.fuel_pump_id,
        site_id=case.site_id,
        start_reading_id=case.start_reading_id,
        end_reading_id=case.end_reading_id,
        meter_delta_liters=case.meter_delta_liters,
        approved_issue_liters=case.approved_issue_liters,
        variance_liters=case.variance_liters,
        variance_percent=case.variance_percent,
        tolerance_liters=case.tolerance_liters,
        tolerance_percent=case.tolerance_percent,
        qualification_reason=cast(QualificationReason, case.qualification_reason),
        created_by=case.created_by,
        status=current_status,
        assignment=assignment,
    )


def _case(auth: Authorized, case_id: uuid.UUID) -> FuelPumpAnomalyCase:
    query = select(FuelPumpAnomalyCase).where(
        FuelPumpAnomalyCase.tenant_id == auth.tenant_id,
        FuelPumpAnomalyCase.fuel_pump_anomaly_case_id == case_id,
    )
    case = auth.db.scalar(query)
    if case is None or not auth.scope.covers_site(case.site_id):
        raise AppError("NOT_FOUND")
    return case


@router.post(
    "/fuel/pumps/{fuel_pump_id}/anomaly-cases",
    response_model=AnomalyCaseOut,
    status_code=status.HTTP_201_CREATED,
)
def open_anomaly_case(fuel_pump_id: uuid.UUID, body: AnomalyOpen, auth: Manage) -> AnomalyCaseOut:
    pump_query = select(FuelPump).where(
        FuelPump.tenant_id == auth.tenant_id,
        FuelPump.fuel_pump_id == fuel_pump_id,
    )
    if not auth.scope.tenant_wide:
        pump_query = pump_query.where(FuelPump.site_id.in_(auth.scope.site_ids))
    pump = auth.db.scalar(pump_query.with_for_update())
    if pump is None:
        raise AppError("NOT_FOUND")
    if body.start_reading_id == body.end_reading_id:
        raise AppError("CONFLICT")
    readings = auth.db.scalars(
        select(FuelPumpMeterReading).where(
            FuelPumpMeterReading.tenant_id == auth.tenant_id,
            FuelPumpMeterReading.fuel_pump_id == fuel_pump_id,
            FuelPumpMeterReading.fuel_pump_meter_reading_id.in_((body.start_reading_id, body.end_reading_id)),
        )
    ).all()
    if len(readings) != 2:
        raise AppError("NOT_FOUND")
    by_id = {row.fuel_pump_meter_reading_id: row for row in readings}
    start = by_id[body.start_reading_id]
    end = by_id[body.end_reading_id]
    if (start.measured_at, start.fuel_pump_meter_reading_id) >= (
        end.measured_at,
        end.fuel_pump_meter_reading_id,
    ):
        raise AppError("CONFLICT")
    # Le rapprochement est défini entre deux relevés consécutifs.
    intervening = auth.db.scalar(
        select(FuelPumpMeterReading.fuel_pump_meter_reading_id)
        .where(
            FuelPumpMeterReading.tenant_id == auth.tenant_id,
            FuelPumpMeterReading.fuel_pump_id == fuel_pump_id,
            FuelPumpMeterReading.measured_at > start.measured_at,
            FuelPumpMeterReading.measured_at < end.measured_at,
        )
        .limit(1)
    )
    if intervening is not None:
        raise AppError("CONFLICT")
    existing = auth.db.scalar(
        select(FuelPumpAnomalyCase).where(
            FuelPumpAnomalyCase.tenant_id == auth.tenant_id,
            FuelPumpAnomalyCase.fuel_pump_id == fuel_pump_id,
            FuelPumpAnomalyCase.start_reading_id == body.start_reading_id,
            FuelPumpAnomalyCase.end_reading_id == body.end_reading_id,
        )
    )
    if existing is not None:
        raise AppError("CONFLICT")
    reconciliation = service.reconcile_pump_interval(auth, pump, start, end)
    if reconciliation["is_anomaly"] is not True:
        raise AppError(
            "FUEL_INTERVAL_NOT_ANOMALOUS",
            details={
                "variance_liters": str(reconciliation["variance_liters"]),
                "variance_percent": str(reconciliation["variance_percent"]),
                "tolerance_liters": str(reconciliation["tolerance_liters"]),
                "tolerance_percent": str(reconciliation["tolerance_percent"]),
            },
        )
    variance_liters = cast(Decimal, reconciliation["variance_liters"])
    qualification_reason: QualificationReason = (
        "METER_VOLUME_EXCEEDS_APPROVED_ISSUES"
        if variance_liters > 0
        else "APPROVED_ISSUES_EXCEED_METER_VOLUME"
    )
    case = FuelPumpAnomalyCase(
        tenant_id=auth.tenant_id,
        site_id=pump.site_id,
        fuel_pump_id=fuel_pump_id,
        start_reading_id=body.start_reading_id,
        end_reading_id=body.end_reading_id,
        meter_delta_liters=cast(Decimal, reconciliation["meter_delta_liters"]),
        approved_issue_liters=cast(Decimal, reconciliation["approved_issue_liters"]),
        variance_liters=variance_liters,
        variance_percent=cast(Decimal, reconciliation["variance_percent"]),
        tolerance_liters=cast(Decimal, reconciliation["tolerance_liters"]),
        tolerance_percent=cast(Decimal, reconciliation["tolerance_percent"]),
        qualification_reason=qualification_reason,
        created_by=auth.user_id,
    )
    auth.db.add(case)
    auth.db.flush()
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="fuel.pump.anomaly.open",
        entity_type="fuel",
        entity_id=case.fuel_pump_anomaly_case_id,
        site_id=pump.site_id,
        reason=qualification_reason,
        changed_fields=("qualification_snapshot",),
    )
    output = _case_output(case, "OPEN")
    auth.db.commit()
    return output


@router.get("/fuel/anomaly-cases", response_model=Page[AnomalyCaseOut])
def list_anomaly_cases(
    auth: Read,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    status_filter: Annotated[AnomalyStatus | None, Query(alias="status")] = None,
) -> Page[AnomalyCaseOut]:
    if site_id is not None and not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    condition = [FuelPumpAnomalyCase.tenant_id == auth.tenant_id]
    if not auth.scope.tenant_wide:
        condition.append(FuelPumpAnomalyCase.site_id.in_(auth.scope.site_ids))
    if site_id is not None:
        condition.append(FuelPumpAnomalyCase.site_id == site_id)
    latest_status = (
        select(FuelPumpAnomalyEvent.event_type)
        .where(
            FuelPumpAnomalyEvent.tenant_id == FuelPumpAnomalyCase.tenant_id,
            FuelPumpAnomalyEvent.fuel_pump_anomaly_case_id == FuelPumpAnomalyCase.fuel_pump_anomaly_case_id,
        )
        .order_by(
            FuelPumpAnomalyEvent.occurred_at.desc(),
            FuelPumpAnomalyEvent.fuel_pump_anomaly_event_id.desc(),
        )
        .limit(1)
        .correlate(FuelPumpAnomalyCase)
        .scalar_subquery()
    )
    current_status = func.coalesce(latest_status, "OPEN").label("current_status")
    query = select(FuelPumpAnomalyCase, current_status).where(*condition)
    if status_filter is not None:
        query = query.where(current_status == status_filter)
    count = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.execute(
        query.order_by(FuelPumpAnomalyCase.created_at.desc()).offset(page.offset).limit(page.page_size)
    ).all()
    assigned = _current_assignments(auth, [case.fuel_pump_anomaly_case_id for case, _ in rows])
    return Page(
        items=[
            _case_output(case, cast(AnomalyStatus, row_status), assigned.get(case.fuel_pump_anomaly_case_id))
            for case, row_status in rows
        ],
        total=count,
        page=page.page,
        page_size=page.page_size,
    )


@router.post(
    "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/events",
    response_model=AnomalyEventOut,
    status_code=status.HTTP_201_CREATED,
)
def record_anomaly_event(
    fuel_pump_anomaly_case_id: uuid.UUID, body: AnomalyEventCreate, auth: Manage
) -> AnomalyEventOut:
    case = _case(auth, fuel_pump_anomaly_case_id)
    current = _lock_case(auth, case)
    allowed = {
        None: {"ACKNOWLEDGED"},
        "ACKNOWLEDGED": {"JUSTIFIED"},
        "JUSTIFIED": {"CLOSED"},
        "CLOSED": set(),
    }
    if body.event_type not in allowed[current]:
        raise AppError("CONFLICT")
    if body.event_type == "CLOSED" and case.created_by == auth.user_id:
        raise AppError("CONFLICT")
    event = FuelPumpAnomalyEvent(
        tenant_id=auth.tenant_id,
        fuel_pump_anomaly_case_id=case.fuel_pump_anomaly_case_id,
        event_type=body.event_type,
        justification=body.justification,
        actor_user_id=auth.user_id,
    )
    auth.db.add(event)
    auth.db.flush()
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="fuel.pump.anomaly.event",
        entity_type="fuel",
        entity_id=case.fuel_pump_anomaly_case_id,
        site_id=case.site_id,
    )
    auth.db.commit()
    return AnomalyEventOut.model_validate(event, from_attributes=True)


@router.get("/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/events", response_model=Page[AnomalyEventOut])
def list_anomaly_events(
    fuel_pump_anomaly_case_id: uuid.UUID, auth: Read, page: Pagination
) -> Page[AnomalyEventOut]:
    case = _case(auth, fuel_pump_anomaly_case_id)
    condition = (
        FuelPumpAnomalyEvent.tenant_id == auth.tenant_id,
        FuelPumpAnomalyEvent.fuel_pump_anomaly_case_id == case.fuel_pump_anomaly_case_id,
    )
    total = auth.db.scalar(select(func.count()).select_from(FuelPumpAnomalyEvent).where(*condition)) or 0
    rows = auth.db.scalars(
        select(FuelPumpAnomalyEvent)
        .where(*condition)
        .order_by(FuelPumpAnomalyEvent.occurred_at)
        .offset(page.offset)
        .limit(page.page_size)
    ).all()
    return Page(
        items=[AnomalyEventOut.model_validate(e, from_attributes=True) for e in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.get("/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/assignees", response_model=AnomalyAssignees)
def list_anomaly_assignees(fuel_pump_anomaly_case_id: uuid.UUID, auth: Manage) -> AnomalyAssignees:
    """Personnes pouvant traiter ce dossier : elles détiennent la même permission sur son site."""
    case = _case(auth, fuel_pump_anomaly_case_id)
    return AnomalyAssignees(items=permission_holders(auth, MANAGE, case.site_id))


@router.post(
    "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/assignments",
    response_model=AnomalyAssignmentOut,
    status_code=status.HTTP_201_CREATED,
)
def assign_anomaly_case(
    fuel_pump_anomaly_case_id: uuid.UUID, body: AnomalyAssignmentCreate, auth: Manage
) -> AnomalyAssignmentOut:
    """Désigne ou remplace le responsable d'un dossier non clôturé ; un remplacement est motivé.

    L'affectation ne fait pas avancer le traitement et ne retire à personne le droit de l'effectuer.
    """
    case = _case(auth, fuel_pump_anomaly_case_id)
    case_id = case.fuel_pump_anomaly_case_id
    if _lock_case(auth, case) == "CLOSED":
        raise AppError("CONFLICT")
    current = _current_assignments(auth, [case_id]).get(case_id)
    if (current.fuel_pump_anomaly_assignment_id if current else None) != body.current_assignment_id:
        raise AppError("CONFLICT")
    if current is not None and current.assignee_user_id == body.assignee_user_id:
        raise AppError("CONFLICT")
    reason = (body.reason or "").strip() or None
    if current is not None and (reason is None or len(reason) < 10):
        raise AppError("VALIDATION_ERROR", details=[{"field": "reason", "type": "missing"}])
    if not permission_holders(auth, MANAGE, case.site_id, {body.assignee_user_id}):
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "assignee_user_id"}])
    assignment = FuelPumpAnomalyAssignment(
        tenant_id=auth.tenant_id,
        fuel_pump_anomaly_case_id=case_id,
        assignee_user_id=body.assignee_user_id,
        reason=reason,
        actor_user_id=auth.user_id,
    )
    auth.db.add(assignment)
    auth.db.flush()
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="fuel.pump.anomaly.assign",
        entity_type="fuel",
        entity_id=case_id,
        site_id=case.site_id,
        reason=reason,
        before={"assignee_user_id": str(current.assignee_user_id) if current else None},
        after={"assignee_user_id": str(body.assignee_user_id)},
        changed_fields=("assignee_user_id",),
    )
    output = _assignments_out(auth, [assignment])[0]
    auth.db.commit()
    return output


@router.get(
    "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/assignments",
    response_model=Page[AnomalyAssignmentOut],
)
def list_anomaly_assignments(
    fuel_pump_anomaly_case_id: uuid.UUID, auth: Read, page: Pagination
) -> Page[AnomalyAssignmentOut]:
    case = _case(auth, fuel_pump_anomaly_case_id)
    item = FuelPumpAnomalyAssignment
    condition = (
        item.tenant_id == auth.tenant_id,
        item.fuel_pump_anomaly_case_id == case.fuel_pump_anomaly_case_id,
    )
    total = auth.db.scalar(select(func.count()).select_from(item).where(*condition)) or 0
    rows = auth.db.scalars(
        select(item)
        .where(*condition)
        .order_by(item.assigned_at.desc(), item.fuel_pump_anomaly_assignment_id.desc())
        .offset(page.offset)
        .limit(page.page_size)
    ).all()
    return Page(items=_assignments_out(auth, rows), page=page.page, page_size=page.page_size, total=total)
