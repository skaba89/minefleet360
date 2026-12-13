"""Transport HTTP des passerelles IoT : désactivé par défaut (MF_IOT_TELEMETRY_ENABLED)."""

from typing import Annotated, Any, Literal
from uuid import UUID

from anyio import fail_after
from fastapi import APIRouter, Header, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.authz.dependencies import ClockDep, DbSession, SettingsDep, reject_unknown_query
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.security import parse_composite_token
from app.iot.telemetry_service import check_source_rate, ingest_tpms_telemetry, telemetry_policy
from app.iot.tpms_request import MAX_TPMS_PAYLOAD_BYTES, TpmsMessage

TOKEN_PREFIX = "iot_"  # noqa: S105  # préfixe public de routage, pas un secret
BODY_TIMEOUT_SECONDS = 10

router = APIRouter(prefix="/iot/telemetry", tags=["iot"], route_class=SecuredRoute)

# Le corps est lu en flux borné : le contrat est donc déclaré explicitement dans OpenAPI.
_OPENAPI: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/json": {"schema": TpmsMessage.model_json_schema()}},
    }
}


class TelemetryAck(BaseModel):
    """Accusé neutre : aucune observation ni seuil n'est renvoyé à l'équipement."""

    status: Literal["ACCEPTED", "REPLAYED"]
    measurement_id: UUID


async def _read_body(request: Request) -> bytes:
    payload = bytearray()
    try:
        with fail_after(BODY_TIMEOUT_SECONDS):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > MAX_TPMS_PAYLOAD_BYTES:
                    raise AppError("VALIDATION_ERROR", message_fr="Message TPMS trop volumineux.")
                payload.extend(chunk)
    except TimeoutError:
        raise AppError("VALIDATION_ERROR", message_fr="Réception TPMS trop lente.") from None
    return bytes(payload)


@router.post("/tpms", response_model=TelemetryAck, openapi_extra=_OPENAPI)
async def tpms_telemetry(
    request: Request,
    db: DbSession,
    clock: ClockDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> TelemetryAck:
    """Authentification machine dédiée : jamais un compte utilisateur ni un périmètre fourni en JSON.

    200 ACCEPTED (nouvelle mesure) ou REPLAYED (rejeu identique, sûr après perte de réponse) ;
    409 si l'identifiant d'événement porte déjà une autre mesure.
    """
    policy = telemetry_policy(settings)
    if policy is None:
        raise AppError("NOT_FOUND")
    await run_in_threadpool(check_source_rate, clock.now())
    prefix = f"Bearer {TOKEN_PREFIX}"
    raw = authorization.removeprefix(prefix) if authorization and authorization.startswith(prefix) else None
    credential = parse_composite_token(raw)
    if credential is None:
        raise AppError("AUTH_REQUIRED")
    reject_unknown_query(request)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise AppError("VALIDATION_ERROR", message_fr="Type de contenu application/json exigé.")
    # Aucune transaction ni verrou pendant l'attente du corps ; l'heure de réception suit la lecture.
    payload = await _read_body(request)

    def persist() -> TelemetryAck:
        status, measurement_id = ingest_tpms_telemetry(
            db, credential=credential, payload=payload, received_at=clock.now(), policy=policy
        )
        return TelemetryAck(status=status, measurement_id=measurement_id)

    return await run_in_threadpool(persist)
