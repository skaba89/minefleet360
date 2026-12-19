import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import AwareDatetime, BaseModel

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import IfMatch, Page, Pagination, etag
from app.core.idempotency import optional_idempotency_key
from app.dispatch import service, weighing
from app.dispatch.cycle_statistics import CycleStatistics, cycle_statistics
from app.dispatch.mining_http import router as mining_readiness_router
from app.dispatch.models import Material, SiteLocation
from app.dispatch.schemas import (
    IndicatorsOut,
    LocationCreate,
    LocationOut,
    LocationUpdate,
    MaterialCreate,
    MaterialOut,
    MaterialUpdate,
    MissionCreate,
    MissionEventCreate,
    MissionOut,
    MissionStatus,
    WeighingCorrection,
    WeighingCreate,
    WeighingOut,
    WeighingStatus,
    WeighingVoid,
)
from app.dispatch.suggestions import DispatchSuggestionsOut, dispatch_suggestions
from app.ingestion.field_replay import FieldReplay, MissionEventReplay
from app.legal.contracts import billable_transport_contracts

router = APIRouter(tags=["dispatch"], route_class=SecuredRoute)

LocationRead = Annotated[Authorized, Depends(Require("dispatch.location.read"))]
LocationManage = Annotated[Authorized, Depends(Require("dispatch.location.manage"))]
MaterialRead = Annotated[Authorized, Depends(Require("dispatch.material.read"))]
MaterialManage = Annotated[Authorized, Depends(Require("dispatch.material.manage"))]
MissionRead = Annotated[Authorized, Depends(Require("dispatch.mission.read"))]


def _location(location: SiteLocation, response: Response | None = None) -> LocationOut:
    if response is not None:
        response.headers["ETag"] = etag(location.row_version)
    return LocationOut.model_validate(location, from_attributes=True)


def _material(material: Material, response: Response | None = None) -> MaterialOut:
    if response is not None:
        response.headers["ETag"] = etag(material.row_version)
    return MaterialOut.model_validate(material, from_attributes=True)


@router.get("/site-locations", response_model=list[LocationOut])
def list_locations(
    auth: LocationRead, site_id: uuid.UUID | None = None, include_inactive: bool = False
) -> list[LocationOut]:
    return [
        _location(loc)
        for loc in service.list_locations(auth, site_id=site_id, include_inactive=include_inactive)
    ]


@router.post("/site-locations", status_code=status.HTTP_201_CREATED, response_model=LocationOut)
def create_location(body: LocationCreate, auth: LocationManage, response: Response) -> LocationOut:
    return _location(service.create_location(auth, body), response)


@router.patch("/site-locations/{site_location_id}", response_model=LocationOut)
def update_location(
    site_location_id: uuid.UUID,
    body: LocationUpdate,
    auth: LocationManage,
    version: IfMatch,
    response: Response,
) -> LocationOut:
    return _location(service.update_location(auth, site_location_id, body, version), response)


@router.get("/materials", response_model=list[MaterialOut])
def list_materials(auth: MaterialRead, include_inactive: bool = False) -> list[MaterialOut]:
    return [_material(m) for m in service.list_materials(auth, include_inactive=include_inactive)]


@router.post("/materials", status_code=status.HTTP_201_CREATED, response_model=MaterialOut)
def create_material(body: MaterialCreate, auth: MaterialManage, response: Response) -> MaterialOut:
    return _material(service.create_material(auth, body), response)


@router.patch("/materials/{material_id}", response_model=MaterialOut)
def update_material(
    material_id: uuid.UUID, body: MaterialUpdate, auth: MaterialManage, version: IfMatch, response: Response
) -> MaterialOut:
    return _material(service.update_material(auth, material_id, body, version), response)


@router.get("/missions", response_model=Page[MissionOut], response_model_exclude_unset=True)
def list_missions(
    auth: MissionRead,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    vehicle_id: uuid.UUID | None = None,
    status_filter: Annotated[MissionStatus | None, Query(alias="status")] = None,
    open_only: bool = False,
) -> Page[MissionOut]:
    items, total = service.list_missions(
        auth, page, site_id=site_id, status=status_filter, vehicle_id=vehicle_id, open_only=open_only
    )
    return Page(
        items=service.missions_out(auth, items), page=page.page, page_size=page.page_size, total=total
    )


@router.get("/missions/{mission_id}", response_model=MissionOut, response_model_exclude_unset=True)
def get_mission(mission_id: uuid.UUID, auth: MissionRead, response: Response) -> MissionOut:
    out = service.missions_out(auth, [service.mission_in_scope(auth, mission_id)], detail=True)[0]
    response.headers["ETag"] = etag(out.row_version)
    return out


@router.post(
    "/missions",
    status_code=status.HTTP_201_CREATED,
    response_model=MissionOut,
    response_model_exclude_unset=True,
)
def create_mission(
    body: MissionCreate,
    auth: Annotated[Authorized, Depends(Require("dispatch.mission.create"))],
    response: Response,
) -> MissionOut:
    out = service.create_mission(auth, body)
    response.headers["ETag"] = etag(out.row_version)
    return out


class MissionContractOut(BaseModel):
    contract_id: uuid.UUID
    site_id: uuid.UUID
    reference: str
    counterparty_name: str


@router.get("/dispatch/billable-contracts", response_model=list[MissionContractOut])
def billable_contracts(
    auth: Annotated[Authorized, Depends(Require("dispatch.mission.create"))],
) -> list[MissionContractOut]:
    """Contrats de transport approuvés des sites couverts, rattachables à une nouvelle mission."""
    return [
        MissionContractOut(
            contract_id=c.contract_id,
            site_id=c.site_id,
            reference=c.reference,
            counterparty_name=c.counterparty_name,
        )
        for c in billable_transport_contracts(auth.db)
        if auth.scope.covers_site(c.site_id)
    ]


@router.get("/sites/{site_id}/dispatch/suggestions", response_model=DispatchSuggestionsOut)
def site_dispatch_suggestions(
    site_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("dispatch.mission.create"))],
    payload_kg: Annotated[int | None, Query(ge=1, le=1_000_000)] = None,
) -> DispatchSuggestionsOut:
    """Suggestions d'affectation classées, à valider par un humain (P8-13, P9-14) : rien n'est créé.

    `payload_kg` (facultatif) : charge prévue, comparée à la capacité nominale de chaque engin.
    """
    return dispatch_suggestions(auth, site_id, payload_kg)


@router.post("/missions/{mission_id}/events", response_model=MissionOut, response_model_exclude_unset=True)
def record_event(
    mission_id: uuid.UUID,
    body: MissionEventCreate,
    auth: Annotated[Authorized, Depends(Require("dispatch.mission.progress"))],
    version: IfMatch,
    response: Response,
) -> MissionOut:
    if body.client_event_id is None:
        out = service.record_event(auth, mission_id, body, version)
    else:
        # Envoi sous identifiant client (file hors ligne) : tracé dans le journal d'ingestion (P12-11).
        replay = MissionEventReplay(
            auth,
            mission_id,
            event_type=body.event_type,
            client_event_id=body.client_event_id,
            occurred_at=body.occurred_at,
        )
        with replay.guard():
            out = service.record_event(auth, mission_id, body, version, journal=replay)
    response.headers["ETag"] = etag(out.row_version)
    return out


# --- Pesées et indicateurs (lot 2b) ---------------------------------------------------------------------

WeighingRead = Annotated[Authorized, Depends(Require("dispatch.weighing.read"))]
WeighingCorrect = Annotated[Authorized, Depends(Require("dispatch.weighing.correct"))]


@router.get("/weighing-tickets", response_model=Page[WeighingOut])
def list_weighing_tickets(
    auth: WeighingRead,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    mission_id: uuid.UUID | None = None,
    status_filter: Annotated[WeighingStatus | None, Query(alias="status")] = None,
    overload: bool | None = None,
    live_only: bool = False,
    period_start: AwareDatetime | None = None,
    period_end: AwareDatetime | None = None,
) -> Page[WeighingOut]:
    items, total = weighing.list_tickets(
        auth,
        page,
        site_id=site_id,
        mission_id=mission_id,
        status=status_filter,
        overload=overload,
        live_only=live_only,
        period_start=period_start,
        period_end=period_end,
    )
    return Page(
        items=weighing.tickets_out(auth, items), page=page.page, page_size=page.page_size, total=total
    )


@router.get("/weighing-tickets/{weighing_ticket_id}", response_model=WeighingOut)
def get_weighing_ticket(weighing_ticket_id: uuid.UUID, auth: WeighingRead) -> WeighingOut:
    return weighing.tickets_out(auth, [weighing.ticket_in_scope(auth, weighing_ticket_id)])[0]


@router.post("/weighing-tickets", status_code=status.HTTP_201_CREATED, response_model=WeighingOut)
def record_weighing_ticket(
    body: WeighingCreate,
    auth: Annotated[Authorized, Depends(Require("dispatch.weighing.record"))],
    response: Response,
    idempotency_key: Annotated[str | None, Depends(optional_idempotency_key)],
) -> WeighingOut:
    if idempotency_key is None:
        out, created = weighing.record_ticket(auth, body)
        if not created:
            response.status_code = status.HTTP_200_OK  # renvoi identique (RM-074)
        return out
    # Pesée rejouée depuis la file terrain (même contrat que POST /fuel/issues) : clé liée au tenant ET
    # au compte authentifié, corps empreinté, permission et portée revérifiées à chaque envoi.
    payload = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
    # Chaque envoi est tracé dans le journal d'ingestion (flux FIELD_REPLAY, P11-09).
    replay = FieldReplay(
        auth,
        "weighing_ticket",
        key=idempotency_key,
        path="/weighing-tickets",
        payload=payload,
        site_id=None,
        event_at=body.weighed_at,
        event_field="weighed_at",
    )
    with replay.guard():
        owned = replay.claim()
        if owned.replay is not None:
            if owned.replay.resource_type != "weighing_ticket":
                raise AppError("IDEMPOTENCY_KEY_REUSED")
            ticket = weighing.ticket_in_scope(auth, owned.replay.resource_id)
            response.headers["Idempotency-Replayed"] = "true"
            return weighing.tickets_out(auth, [ticket])[0]
        out, created = weighing.record_ticket(auth, body, idempotency_claim=owned)
        if not created:
            response.status_code = status.HTTP_200_OK  # renvoi identique (RM-074)
        return out


@router.post("/weighing-tickets/{weighing_ticket_id}/approve", response_model=WeighingOut)
def approve_weighing_ticket(
    weighing_ticket_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("dispatch.weighing.approve"))],
) -> WeighingOut:
    return weighing.approve(auth, weighing_ticket_id)


@router.post("/weighing-tickets/{weighing_ticket_id}/void", response_model=WeighingOut)
def void_weighing_ticket(
    weighing_ticket_id: uuid.UUID, body: WeighingVoid, auth: WeighingCorrect
) -> WeighingOut:
    return weighing.void(auth, weighing_ticket_id, body.reason_code)


@router.post(
    "/weighing-tickets/{weighing_ticket_id}/correct",
    status_code=status.HTTP_201_CREATED,
    response_model=WeighingOut,
)
def correct_weighing_ticket(
    weighing_ticket_id: uuid.UUID, body: WeighingCorrection, auth: WeighingCorrect, response: Response
) -> WeighingOut:
    out, created = weighing.correct(auth, weighing_ticket_id, body)
    if not created:
        response.status_code = status.HTTP_200_OK  # renvoi identique après coupure (revue L2B-R-09)
    return out


@router.get("/dispatch-indicators", response_model=IndicatorsOut)
def dispatch_indicators(
    auth: Annotated[Authorized, Depends(Require("dispatch.indicators.read"))],
    site_id: uuid.UUID | None = None,
    period_start: AwareDatetime | None = None,
    period_end: AwareDatetime | None = None,
) -> IndicatorsOut:
    return weighing.indicators(auth, site_id=site_id, period_start=period_start, period_end=period_end)


@router.get("/dispatch-indicators/cycles", response_model=CycleStatistics)
def dispatch_cycle_statistics(
    auth: Annotated[Authorized, Depends(Require("dispatch.indicators.read"))],
    site_id: uuid.UUID | None = None,
    period_start: AwareDatetime | None = None,
    period_end: AwareDatetime | None = None,
) -> CycleStatistics:
    """Temps de rotation par trajet : durée habituelle, dispersion et rotations inhabituelles à examiner."""
    return cycle_statistics(auth, site_id=site_id, period_start=period_start, period_end=period_end)


router.include_router(mining_readiness_router)
