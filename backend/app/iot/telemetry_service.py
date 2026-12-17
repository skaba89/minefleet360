"""Transaction complète d'un événement TPMS reçu par HTTP.

Compose les contrôles existants : authentification de la passerelle, débit par identifiant,
décodage borné, horodatage, idempotence, écriture et observations à revoir. Les observations
ne sont ni une alarme certifiée ni une commande du véhicule.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.core.ratelimit import FailureLimiter
from app.core.request_context import get_request_meta
from app.core.security import CompositeToken
from app.core.tenancy import set_tenant_context
from app.ingestion.journal import IngestionTrace, Reason, bytes_digest
from app.iot.ingestion_review import ingest_and_review
from app.iot.machine_auth import authenticate_gateway
from app.iot.measurement_identity import measurement_digest
from app.iot.measurement_time import validate_measurement_time
from app.iot.models import IoTSensor
from app.iot.tpms_request import decode_tpms_message
from app.iot.wheel_ingestion_service import check_gateway_rate
from app.iot.wheel_review_rules import ReviewLimits

SOURCE_RATE_LIMIT = 1000
SOURCE_RATE_WINDOW = timedelta(minutes=1)


@dataclass(frozen=True)
class TelemetryPolicy:
    limits: ReviewLimits
    future_tolerance: timedelta
    maximum_age: timedelta


def telemetry_policy(settings: Settings) -> TelemetryPolicy | None:
    """None tant que l'exploitant n'a pas activé l'ingestion avec des seuils approuvés."""
    low, high, hot = (
        settings.iot_review_min_pressure_kpa,
        settings.iot_review_max_pressure_kpa,
        settings.iot_review_max_temperature_c,
    )
    if not settings.iot_telemetry_enabled or low is None or high is None or hot is None:
        return None
    return TelemetryPolicy(
        limits=ReviewLimits(low, high, hot),
        future_tolerance=timedelta(seconds=settings.iot_future_tolerance_seconds),
        maximum_age=timedelta(seconds=settings.iot_maximum_age_seconds),
    )


def check_source_rate(now: datetime) -> None:
    """Borne avant authentification, par adresse ; clé distincte du GPS pour qu'un afflux de
    traceurs derrière le même NAT n'empêche pas les mesures de roue, et inversement."""
    meta = get_request_meta()
    key = f"iot-source:{meta.ip_address if meta else 'unknown'}"
    limiter = FailureLimiter("source", SOURCE_RATE_LIMIT, SOURCE_RATE_WINDOW)
    if limiter.is_blocked(key, now):
        raise AppError("RATE_LIMITED", headers={"Retry-After": str(int(SOURCE_RATE_WINDOW.total_seconds()))})
    limiter.record_failure(key, now)


def _write_detached(trace: IngestionTrace) -> None:
    """Trace d'un refus, hors de la transaction annulée de la requête, sous la société authentifiée."""
    trace.write_detached(lambda session: set_tenant_context(session, trace.tenant_id))


def ingest_tpms_telemetry(
    db: Session,
    *,
    credential: CompositeToken,
    payload: bytes,
    received_at: datetime,
    policy: TelemetryPolicy,
) -> tuple[Literal["ACCEPTED", "REPLAYED"], UUID]:
    """Valide (commit) une mesure nouvelle ou reconnaît un rejeu identique."""
    # Le tenant du jeton n'est qu'un sélecteur RLS jusqu'à la vérification du secret.
    set_tenant_context(db, credential.tenant_id)
    gateway = authenticate_gateway(
        db,
        tenant_id=credential.tenant_id,
        credential_id=credential.record_id,
        secret=credential.secret,
        now=received_at,
    )
    if gateway is None:
        raise AppError("AUTH_REQUIRED")
    # Journal d'ingestion (0113) : seulement après authentification de la passerelle, jamais avant.
    trace = IngestionTrace(
        flow="IOT_TPMS",
        tenant_id=gateway.tenant_id,
        received_at=received_at,
        payload_digest=bytes_digest(payload),
        site_id=gateway.site_id,
        source_ref=gateway.gateway_id,
    )
    reason: Reason = "CONTRACT_INVALID"
    try:
        message = decode_tpms_message(payload)
        measurement = message.to_measurement()
        trace.device_ref = message.sensor_external_id
        trace.dedup_key = f"{message.sensor_external_id}#{measurement.external_event_id}"
        trace.source_recorded_at = measurement.measured_at
        trace.payload_digest = measurement_digest(measurement)
        sensor = db.scalar(
            select(IoTSensor).where(
                IoTSensor.tenant_id == gateway.tenant_id,
                IoTSensor.gateway_id == gateway.gateway_id,
                IoTSensor.external_id == message.sensor_external_id,
                IoTSensor.status == "REGISTERED",
            )
        )
        if sensor is None:
            reason = "SENSOR_UNKNOWN"
            raise AppError("NOT_FOUND", message_fr="Capteur inconnu de cette passerelle.")
        if sensor.sensor_kind != measurement.sensor_kind:
            reason = "SENSOR_KIND_MISMATCH"
            raise AppError("VALIDATION_ERROR", message_fr="Type de mesure incompatible avec le capteur.")
        try:
            validate_measurement_time(
                measurement,
                received_at,
                future_tolerance=policy.future_tolerance,
                maximum_age=policy.maximum_age,
            )
        except ValueError:
            reason = "TIMESTAMP_OUT_OF_WINDOW"
            raise AppError(
                "VALIDATION_ERROR", message_fr="Horodatage de mesure hors de la fenêtre acceptée."
            ) from None
    except AppError:
        # Un message refusé consomme aussi le budget de la passerelle (compté une seule fois :
        # le chemin nominal est compté par ingest_wheel_event).
        check_gateway_rate(gateway.tenant_id, credential.record_id, received_at)
        # Trace écrite après la limite de débit : une passerelle bloquée n'écrit plus rien.
        trace.outcome("REJECTED", reason)
        _write_detached(trace)
        raise
    result = ingest_and_review(
        db,
        tenant_id=gateway.tenant_id,
        credential_id=credential.record_id,
        secret=credential.secret,
        sensor_id=sensor.sensor_id,
        measurement=measurement,
        received_at=received_at,
        future_tolerance=policy.future_tolerance,
        maximum_age=policy.maximum_age,
        limits=policy.limits,
    )
    if result is None:  # révocation ou retrait validé entre les deux lectures
        trace.outcome("REJECTED", "SOURCE_INACTIVE")
        _write_detached(trace)
        raise AppError("AUTH_REQUIRED")
    decision, measurement_id, _ = result
    if decision == "CONFLICT":
        trace.outcome(
            "REJECTED", "DUPLICATE_CONFLICT", target_table="iot_wheel_measurement", target_id=measurement_id
        )
        _write_detached(trace)
        raise AppError("CONFLICT", message_fr="Cet identifiant d'événement porte déjà une autre mesure.")
    if decision == "NEW":
        trace.outcome("ACCEPTED", target_table="iot_wheel_measurement", target_id=measurement_id)
    else:
        trace.outcome(
            "DUPLICATE", "DUPLICATE_EVENT", target_table="iot_wheel_measurement", target_id=measurement_id
        )
    # Mesure nouvelle ou rejeu reconnu : même transaction que la mesure et ses observations.
    trace.write(db)
    db.commit()
    return ("ACCEPTED" if decision == "NEW" else "REPLAYED"), measurement_id
