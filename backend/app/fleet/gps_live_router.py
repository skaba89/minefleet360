import uuid
from typing import Annotated

from anyio import fail_after
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from app.authz.dependencies import (
    Authorized,
    ClockDep,
    DbSession,
    Require,
    SettingsDep,
    authenticate,
    reject_unknown_query,
)
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import Page, Pagination
from app.core.security import parse_composite_token
from app.fleet import gps_future_quarantine as quarantine_service
from app.fleet import gps_live_service as service
from app.fleet.gps_deferred_service import PointStatus, ingest_deferred
from app.fleet.gps_deferred_transport import read_deferred_batch
from app.fleet.gps_live_schemas import (
    DriverAccountIn,
    DriverAccountOut,
    GpsVehicleOut,
    PhonePointIn,
    PhoneShareOut,
    PhoneStartIn,
    QuarantineDiscardIn,
    QuarantineOut,
    TrackerCreateIn,
    TrackerOut,
    TrackerProvisionOut,
)
from app.fleet.gps_payload_ingestion import (
    MAX_GPS_PAYLOAD_BYTES,
)
from app.fleet.gps_tracker_ingest import check_source_rate, ingest_tracker

router = APIRouter(tags=["géolocalisation"], route_class=SecuredRoute)
ShareAuth = Annotated[Authorized, Depends(Require("fleet.gps.share"))]
ManageAuth = Annotated[Authorized, Depends(Require("fleet.gps.manage"))]
LinkAuth = Annotated[Authorized, Depends(Require("workforce.driver.link_account"))]


@router.get("/me/gps/vehicles", response_model=Page[GpsVehicleOut])
def sharing_vehicles(auth: ShareAuth, page: Pagination) -> Page[GpsVehicleOut]:
    items, total = service.sharing_vehicles(auth, page)
    return Page(
        items=[GpsVehicleOut.model_validate(v) for v in items],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("/me/gps/shares", response_model=PhoneShareOut, status_code=201)
def start_phone(body: PhoneStartIn, auth: ShareAuth) -> PhoneShareOut:
    return service.start_phone(auth, body)


@router.post("/me/gps/shares/{share_id}/positions", status_code=204)
def phone_point(share_id: uuid.UUID, body: PhonePointIn, auth: ShareAuth) -> Response:
    service.phone_point(auth, share_id, body)
    return Response(status_code=204)


@router.post("/me/gps/shares/{share_id}/deferred-positions")
async def deferred_phone_points(
    share_id: uuid.UUID, request: Request, auth: ShareAuth, settings: SettingsDep
) -> dict[str, PointStatus]:
    # Libère la connexion de lecture avant l'attente réseau (aucun verrou métier).
    if not settings.gps_deferred_enabled:
        raise AppError("NOT_FOUND")
    await run_in_threadpool(auth.db.rollback)
    batch = await read_deferred_batch(request, settings)

    def persist() -> dict[str, PointStatus]:
        # Réévalue session et droits après réception du lot.
        principal = authenticate(auth.db, auth.clock, settings, request.headers.get("authorization"))
        current = Require("fleet.gps.share")(request, principal, auth.db, auth.clock)
        return {str(key): status for key, status in ingest_deferred(current, share_id, batch).items()}

    return await run_in_threadpool(persist)


@router.post("/me/gps/shares/{share_id}/stop", status_code=204)
def stop_phone(share_id: uuid.UUID, auth: ShareAuth) -> Response:
    service.stop_phone(auth, share_id)
    return Response(status_code=204)


@router.get("/vehicles/{vehicle_id}/gps/tracker", response_model=TrackerOut | None)
def tracker(vehicle_id: uuid.UUID, auth: ManageAuth) -> TrackerOut | None:
    binding = service.tracker_for_vehicle(auth, vehicle_id)
    return TrackerOut.model_validate(binding) if binding is not None else None


@router.post("/vehicles/{vehicle_id}/gps/tracker", response_model=TrackerProvisionOut, status_code=201)
def provision_tracker(vehicle_id: uuid.UUID, body: TrackerCreateIn, auth: ManageAuth) -> TrackerProvisionOut:
    return service.provision_tracker(auth, vehicle_id, body)


@router.post("/vehicles/{vehicle_id}/gps/tracker/revoke", status_code=204)
def revoke_tracker(vehicle_id: uuid.UUID, auth: ManageAuth) -> Response:
    service.revoke_tracker(auth, vehicle_id)
    return Response(status_code=204)


@router.get("/vehicles/{vehicle_id}/gps/quarantine", response_model=list[QuarantineOut])
def gps_quarantine(
    vehicle_id: uuid.UUID,
    auth: ManageAuth,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    pending_only: bool = False,
) -> list[QuarantineOut]:
    """§1.3 « Horodatage futur » : parking des points refusés par le contrat
    (0094), tous statuts par défaut — la trace d'un refus reste visible après décision.
    Hors rétention : ni fleet_gps_position, ni alertes, ni métriques."""
    return quarantine_service.list_vehicle_quarantine(
        auth, vehicle_id=vehicle_id, limit=limit, pending_only=pending_only
    )


@router.post(
    "/vehicles/{vehicle_id}/gps/quarantine/{quarantine_id}/discard",
    response_model=QuarantineOut,
)
def discard_gps_quarantine(
    vehicle_id: uuid.UUID,
    quarantine_id: uuid.UUID,
    body: QuarantineDiscardIn,
    auth: ManageAuth,
) -> QuarantineOut:
    """Rejet motivé d'une entrée PENDING ; le refus reste trace (DISCARDED),
    audit gps.quarantine.discard."""
    quarantine_service.discard_quarantined_position(
        auth, vehicle_id=vehicle_id, quarantine_id=quarantine_id, reason=body.reason
    )
    # Relire AVANT le commit : le contexte tenant est transaction-local, un
    # commit le réinitialiserait et la relecture tomberait sous la RLS vide.
    row = quarantine_service.get_quarantined_position(
        auth, vehicle_id=vehicle_id, quarantine_id=quarantine_id
    )
    auth.db.commit()  # le service stage ; la route est l'appelante
    return QuarantineOut.model_validate(row)


@router.get("/drivers/{driver_id}/gps-account", response_model=DriverAccountOut)
def driver_account(driver_id: uuid.UUID, auth: LinkAuth) -> DriverAccountOut:
    return DriverAccountOut(user_account_id=service.driver_account(auth, driver_id))


@router.post("/drivers/{driver_id}/gps-account", response_model=DriverAccountOut)
def link_driver_account(driver_id: uuid.UUID, body: DriverAccountIn, auth: LinkAuth) -> DriverAccountOut:
    return DriverAccountOut(user_account_id=service.driver_account(auth, driver_id, body))


@router.post("/gps/telemetry", status_code=204)
async def tracker_telemetry(
    request: Request,
    db: DbSession,
    clock: ClockDep,
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    """Authentification machine dédiée : jamais un compte utilisateur ou un tenant fourni en JSON."""
    now = clock.now()
    await run_in_threadpool(check_source_rate, now)
    raw = (
        authorization.removeprefix("Bearer gps_")
        if authorization and authorization.startswith("Bearer gps_")
        else None
    )
    credential = parse_composite_token(raw)
    if credential is None:
        raise AppError("AUTH_REQUIRED")
    reject_unknown_query(request)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise AppError("VALIDATION_ERROR")
    payload = bytearray()
    try:
        with fail_after(10):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > MAX_GPS_PAYLOAD_BYTES:
                    raise AppError("VALIDATION_ERROR")
                payload.extend(chunk)
    except TimeoutError:
        raise AppError("VALIDATION_ERROR", message_fr="Réception GPS trop lente.") from None
    # Aucune transaction ni verrou métier pendant l'attente du corps HTTP.
    await run_in_threadpool(ingest_tracker, db, credential, bytes(payload), now)
    return Response(status_code=204)
