import json
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import IfMatch, Page, Pagination, etag
from app.core.idempotency import optional_idempotency_key
from app.fleet import records, service
from app.fleet.gps_latest_read import latest_visible_positions
from app.fleet.gps_schemas import GpsLatestPositionOut
from app.fleet.gps_source_read import active_sources
from app.fleet.models import Vehicle
from app.fleet.schemas import (
    CategoryDocumentsIn,
    CategoryDocumentsOut,
    DocumentCreate,
    DocumentOut,
    DocumentWithdraw,
    MeterKind,
    MeterReadingCreate,
    MeterReadingOut,
    MeterReset,
    StatusHistoryOut,
    VehicleCategoryOut,
    VehicleCreate,
    VehicleDocumentsOut,
    VehicleOut,
    VehicleRetire,
    VehicleStatus,
    VehicleStatusChange,
    VehicleUpdate,
)
from app.ingestion.field_replay import FieldReplay
from app.organization.contracts import site_in_scope

router = APIRouter(tags=["flotte"], route_class=SecuredRoute)


@router.get("/vehicles/gps/latest", response_model=list[GpsLatestPositionOut])
def latest_vehicle_gps(
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.read"))],
    site_id: uuid.UUID | None = None,
) -> list[GpsLatestPositionOut]:
    """Dernier point connu par camion, filtré par tenant et périmètre autorisé."""
    # Filtre `site_id` inexistant, d'une autre société ou hors portée : 404 identique (P12-14b).
    if site_id is not None and site_in_scope(auth.db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    positions = latest_visible_positions(
        auth,
        as_of=auth.clock.now(),
        site_id=str(site_id) if site_id is not None else None,
    )
    active = active_sources(auth, positions)
    return [
        GpsLatestPositionOut.model_validate(position).model_copy(
            update={"source_active": position.gps_position_id in active}
        )
        for position in positions
    ]


def _out(vehicle: Vehicle, response: Response | None = None) -> VehicleOut:
    if response is not None:
        response.headers["ETag"] = etag(vehicle.row_version)
    return VehicleOut.model_validate(vehicle, from_attributes=True)


@router.get("/vehicle-categories", response_model=list[VehicleCategoryOut])
def list_categories(
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle_category.read"))],
) -> list[VehicleCategoryOut]:
    return service.list_categories(auth)


@router.get("/vehicle-categories/{category_id}", response_model=VehicleCategoryOut)
def get_category(
    category_id: uuid.UUID, auth: Annotated[Authorized, Depends(Require("fleet.vehicle_category.read"))]
) -> VehicleCategoryOut:
    return service.get_category(auth, category_id)


@router.get("/vehicles", response_model=Page[VehicleOut])
def list_vehicles(
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.read"))],
    page: Pagination,
    site_id: uuid.UUID | None = None,
    vehicle_category_id: uuid.UUID | None = None,
    status_filter: Annotated[VehicleStatus | None, Query(alias="status")] = None,
    registration_number: Annotated[str | None, Query(max_length=20)] = None,
    fleet_number: Annotated[str | None, Query(max_length=30)] = None,
    include_retired: bool = False,
) -> Page[VehicleOut]:
    items, total = service.list_vehicles(
        auth,
        page,
        site_id=site_id,
        category_id=vehicle_category_id,
        status=status_filter,
        registration=registration_number,
        fleet_number=fleet_number,
        include_retired=include_retired,
    )
    return Page(items=[_out(v) for v in items], page=page.page, page_size=page.page_size, total=total)


@router.get("/vehicles/{vehicle_id}", response_model=VehicleOut)
def get_vehicle(
    vehicle_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.read"))],
    response: Response,
) -> VehicleOut:
    return _out(service.get_vehicle(auth, vehicle_id), response)


@router.get(
    "/vehicles/{vehicle_id}/status-history",
    response_model=list[StatusHistoryOut],
    response_model_exclude_unset=True,
)
def vehicle_status_history(
    vehicle_id: uuid.UUID, auth: Annotated[Authorized, Depends(Require("fleet.vehicle.read"))]
) -> list[StatusHistoryOut]:
    return service.status_history(auth, vehicle_id)


@router.post("/vehicles", status_code=status.HTTP_201_CREATED, response_model=VehicleOut)
def create_vehicle(
    body: VehicleCreate,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.create"))],
    response: Response,
) -> VehicleOut:
    return _out(service.create_vehicle(auth, body), response)


@router.patch("/vehicles/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(
    vehicle_id: uuid.UUID,
    body: VehicleUpdate,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.update"))],
    version: IfMatch,
    response: Response,
) -> VehicleOut:
    return _out(service.update_vehicle(auth, vehicle_id, body, version), response)


@router.post("/vehicles/{vehicle_id}/status", response_model=VehicleOut)
def change_vehicle_status(
    vehicle_id: uuid.UUID,
    body: VehicleStatusChange,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.update_status"))],
    version: IfMatch,
    response: Response,
) -> VehicleOut:
    return _out(service.change_status(auth, vehicle_id, body, version), response)


@router.post("/vehicles/{vehicle_id}/retire", response_model=VehicleOut)
def retire_vehicle(
    vehicle_id: uuid.UUID,
    body: VehicleRetire,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle.deactivate"))],
    version: IfMatch,
    response: Response,
) -> VehicleOut:
    return _out(service.retire_vehicle(auth, vehicle_id, body, version), response)


# --- Compteurs et documents (lot 2c) --------------------------------------------------------------------

DocumentRead = Annotated[Authorized, Depends(Require("fleet.document.read"))]
DocumentManage = Annotated[Authorized, Depends(Require("fleet.document.manage"))]


@router.get("/vehicles/{vehicle_id}/meter-readings", response_model=Page[MeterReadingOut])
def list_meter_readings(
    vehicle_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("fleet.meter.read"))],
    page: Pagination,
    meter_kind: MeterKind | None = None,
) -> Page[MeterReadingOut]:
    items, total = records.list_readings(auth, vehicle_id, page, meter_kind=meter_kind)
    return Page(items=items, page=page.page, page_size=page.page_size, total=total)


@router.post(
    "/vehicles/{vehicle_id}/meter-readings",
    status_code=status.HTTP_201_CREATED,
    response_model=MeterReadingOut,
)
def record_meter_reading(
    vehicle_id: uuid.UUID,
    body: MeterReadingCreate,
    auth: Annotated[Authorized, Depends(Require("fleet.meter.record"))],
    response: Response,
    idempotency_key: Annotated[str | None, Depends(optional_idempotency_key)],
) -> MeterReadingOut:
    if idempotency_key is None:
        return records.record_reading(auth, vehicle_id, body)
    # Relevé rejoué depuis l'outbox terrain : clé liée au tenant ET au compte, corps empreinté (avec l'engin),
    # droits et périmètre revérifiés à chaque envoi.
    payload = json.dumps(
        {"vehicle_id": str(vehicle_id), **body.model_dump(mode="json")}, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    # Chaque envoi est tracé dans le journal d'ingestion (flux FIELD_REPLAY, P11-09).
    replay = FieldReplay(
        auth,
        "vehicle_meter_reading",
        key=idempotency_key,
        path="/vehicles/{vehicle_id}/meter-readings",
        payload=payload,
        site_id=None,
        event_at=body.read_at,
        event_field="read_at",
    )
    with replay.guard():
        owned = replay.claim()
        if owned.replay is not None:
            if owned.replay.resource_type != "vehicle_meter_reading":
                raise AppError("IDEMPOTENCY_KEY_REUSED")
            response.headers["Idempotency-Replayed"] = "true"
            return records.reading_replay(auth, vehicle_id, owned.replay.resource_id)
        return records.record_reading(auth, vehicle_id, body, idempotency_claim=owned)


@router.post(
    "/vehicles/{vehicle_id}/meter-resets", status_code=status.HTTP_201_CREATED, response_model=MeterReadingOut
)
def reset_vehicle_meter(
    vehicle_id: uuid.UUID,
    body: MeterReset,
    auth: Annotated[Authorized, Depends(Require("fleet.meter.reset"))],
) -> MeterReadingOut:
    return records.reset_meter(auth, vehicle_id, body)


@router.get("/vehicles/{vehicle_id}/documents", response_model=VehicleDocumentsOut)
def list_vehicle_documents(vehicle_id: uuid.UUID, auth: DocumentRead) -> VehicleDocumentsOut:
    return records.list_documents(auth, vehicle_id)


@router.get("/vehicle-documents", response_model=list[DocumentOut])
def due_vehicle_documents(
    auth: DocumentRead,
    site_id: uuid.UUID | None = None,
    within_days: Annotated[int, Query(ge=0, le=365)] = 45,
) -> list[DocumentOut]:
    return records.due_documents(auth, site_id=site_id, within_days=within_days)


@router.post(
    "/vehicles/{vehicle_id}/documents", status_code=status.HTTP_201_CREATED, response_model=DocumentOut
)
def create_vehicle_document(
    vehicle_id: uuid.UUID, body: DocumentCreate, auth: DocumentManage, response: Response
) -> DocumentOut:
    out = records.create_document(auth, vehicle_id, body)
    response.headers["ETag"] = etag(out.row_version)
    return out


@router.post("/vehicle-documents/{vehicle_document_id}/withdraw", response_model=DocumentOut)
def withdraw_vehicle_document(
    vehicle_document_id: uuid.UUID,
    body: DocumentWithdraw,
    auth: DocumentManage,
    version: IfMatch,
    response: Response,
) -> DocumentOut:
    out = records.withdraw_document(auth, vehicle_document_id, body.reason_code, version)
    response.headers["ETag"] = etag(out.row_version)
    return out


@router.get("/vehicle-categories/{category_id}/required-documents", response_model=CategoryDocumentsOut)
def get_category_documents(
    category_id: uuid.UUID,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle_category.read"))],
) -> CategoryDocumentsOut:
    return records.category_documents(auth, category_id)


@router.put("/vehicle-categories/{category_id}/required-documents", response_model=CategoryDocumentsOut)
def set_category_documents(
    category_id: uuid.UUID,
    body: CategoryDocumentsIn,
    auth: Annotated[Authorized, Depends(Require("fleet.vehicle_category.manage"))],
) -> CategoryDocumentsOut:
    return records.set_category_documents(auth, category_id, list(body.doc_types))
