"""Authenticated registry endpoints; no machine ingestion or physical activation."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import func, select

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.http import Page, Pagination
from app.iot import service
from app.iot.history_access import authorized_wheel_history
from app.iot.history_projection import WheelHistoryPoint
from app.iot.models import IoTGateway, IoTManufacturer, IoTSensor
from app.iot.review_access import authorized_sensor_reviews
from app.iot.review_assignees import ReviewAssigneeDirectory, list_review_assignees
from app.iot.review_decision import (
    ReviewDecisionCreate,
    WheelReviewDecision,
    list_sensor_review_decisions,
    record_review_decision,
)
from app.iot.review_projection import WheelReviewEvent
from app.iot.review_state import WheelReviewStates, list_sensor_review_states
from app.iot.schemas import (
    GatewayCreate,
    GatewayOut,
    ManufacturerCreate,
    ManufacturerOut,
    SensorCreate,
    SensorOut,
)

router = APIRouter(prefix="/iot", tags=["iot"], route_class=SecuredRoute)

Read = Annotated[Authorized, Depends(Require("iot.registry.read"))]
Manage = Annotated[Authorized, Depends(Require("iot.registry.manage"))]
Decide = Annotated[Authorized, Depends(Require("iot.review.decide"))]
ManufacturerManage = Annotated[Authorized, Depends(Require("iot.manufacturer.create"))]


@router.get("/manufacturers", response_model=Page[ManufacturerOut])
def list_manufacturers(auth: Read, page: Pagination) -> Page[ManufacturerOut]:
    query = select(IoTManufacturer).where(IoTManufacturer.tenant_id == auth.tenant_id)
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(IoTManufacturer.name, IoTManufacturer.manufacturer_id)
        .offset(page.offset)
        .limit(page.page_size)
    )
    return Page(
        items=[ManufacturerOut.model_validate(row) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("/manufacturers", status_code=201, response_model=ManufacturerOut)
def create_manufacturer(body: ManufacturerCreate, auth: ManufacturerManage) -> ManufacturerOut:
    return service.create_manufacturer(auth, body)


@router.get("/gateways", response_model=Page[GatewayOut])
def list_gateways(auth: Read, page: Pagination) -> Page[GatewayOut]:
    query = select(IoTGateway).where(IoTGateway.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(IoTGateway.site_id.in_(auth.scope.site_ids))
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(IoTGateway.created_at, IoTGateway.gateway_id).offset(page.offset).limit(page.page_size)
    )
    return Page(
        items=[GatewayOut.model_validate(row) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("/gateways", status_code=201, response_model=GatewayOut)
def create_gateway(body: GatewayCreate, auth: Manage) -> GatewayOut:
    return service.create_gateway(auth, body)


@router.get("/sensors", response_model=Page[SensorOut])
def list_sensors(auth: Read, page: Pagination) -> Page[SensorOut]:
    query = select(IoTSensor).where(IoTSensor.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(IoTSensor.site_id.in_(auth.scope.site_ids))
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(IoTSensor.created_at, IoTSensor.sensor_id).offset(page.offset).limit(page.page_size)
    )
    return Page(
        items=[SensorOut.model_validate(row) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("/sensors", status_code=201, response_model=SensorOut)
def create_sensor(body: SensorCreate, auth: Manage) -> SensorOut:
    return service.create_sensor(auth, body)


@router.get("/sensors/{sensor_id}/history", response_model=list[WheelHistoryPoint])
def wheel_history(
    sensor_id: UUID,
    auth: Read,
    start: datetime,
    end: datetime,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[WheelHistoryPoint]:
    return authorized_wheel_history(auth, sensor_id=sensor_id, start=start, end=end, limit=limit)


@router.get("/sensors/{sensor_id}/reviews", response_model=list[WheelReviewEvent])
def sensor_reviews(
    sensor_id: UUID,
    auth: Read,
    start: datetime,
    end: datetime,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[WheelReviewEvent]:
    return authorized_sensor_reviews(auth, sensor_id=sensor_id, start=start, end=end, limit=limit)


@router.get("/sensors/{sensor_id}/review-decisions", response_model=list[WheelReviewDecision])
def sensor_review_decisions(
    sensor_id: UUID,
    auth: Read,
    response: Response,
    start: datetime,
    end: datetime,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> list[WheelReviewDecision]:
    """Décisions les plus récentes, en ordre chronologique. En-tête `X-Result-Truncated` si tronqué."""
    rows, truncated = list_sensor_review_decisions(
        auth, sensor_id=sensor_id, start=start, end=end, limit=limit, offset=offset
    )
    response.headers["X-Result-Truncated"] = "true" if truncated else "false"
    return rows


@router.get("/sensors/{sensor_id}/review-states", response_model=WheelReviewStates)
def sensor_review_states(
    sensor_id: UUID,
    auth: Read,
    start: datetime,
    end: datetime,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    unresolved_only: bool = False,
) -> WheelReviewStates:
    """État courant de chaque observation, calculé sur tout son historique de décisions.

    `unresolved_only` ignore `start` : toutes les observations non clôturées, même anciennes."""
    return list_sensor_review_states(
        auth, sensor_id=sensor_id, start=start, end=end, limit=limit, unresolved_only=unresolved_only
    )


@router.get("/sensors/{sensor_id}/review-assignees", response_model=ReviewAssigneeDirectory)
def sensor_review_assignees(
    sensor_id: UUID,
    auth: Decide,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> ReviewAssigneeDirectory:
    """Comptes actifs habilités à décider sur le site du capteur : identifiant et nom seulement."""
    return list_review_assignees(auth, sensor_id=sensor_id, limit=limit)


@router.post("/review-decisions", response_model=WheelReviewDecision)
def create_review_decision(body: ReviewDecisionCreate, auth: Decide) -> WheelReviewDecision:
    return record_review_decision(auth, body)
