"""Journal d'ingestion machine en ajout seul (migration 0113).

Une ligne par message reçu **après** authentification de l'émetteur (traceur GPS ou passerelle TPMS). Un refus
avant authentification n'écrit rien : sinon n'importe qui pourrait remplir la base.

Transaction :
- issue validée par la requête (ACCEPTED, DUPLICATE d'un rejeu TPMS) : même transaction que la ligne produite,
  donc le journal et la table cible ne peuvent pas diverger ;
- issue refusée (la requête répond 409/422 et annule sa transaction) : session détachée, comme la quarantaine
  GPS (`gps_atomic_ingestion.py`), pour que la trace survive à l'annulation ;
- quarantaine GPS : même session détachée que la ligne de quarantaine.

Une panne d'écriture d'une trace détachée ne change jamais la réponse : elle est journalisée
(`ingestion_journal_write_failed`, identifiants et type d'erreur seulement) sur le logger `minefleet.ingest`.
Aucune coordonnée, aucun corps de message, aucun secret n'est écrit dans le journal.
"""

import hashlib
import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import new_detached_session

logger = logging.getLogger("minefleet.ingest")

Flow = Literal["GPS_TRACKER", "IOT_TPMS", "FIELD_REPLAY"]
Status = Literal["ACCEPTED", "DUPLICATE", "REJECTED", "QUARANTINED"]
Reason = Literal[
    "CONTRACT_INVALID",
    "DEVICE_MISMATCH",
    "SOURCE_INACTIVE",
    "POSITION_INVALID",
    "TIMESTAMP_TOO_OLD",
    "TIMESTAMP_FUTURE",
    "TIMESTAMP_OUT_OF_WINDOW",
    "BEFORE_BINDING_ACTIVATION",
    "SEQUENCE_OUT_OF_ORDER",
    "DUPLICATE_SEQUENCE",
    "DUPLICATE_DEVICE_TIME",
    "DUPLICATE_EVENT",
    "DUPLICATE_CONFLICT",
    "SENSOR_UNKNOWN",
    "SENSOR_KIND_MISMATCH",
    # Saisies terrain rejouées (P11-09, migration 0119).
    "DUPLICATE_KEY",
    "DUPLICATE_CONTENT",
    "IDEMPOTENCY_KEY_REUSED",
    "IDEMPOTENCY_IN_PROGRESS",
    "VALIDATION_FAILED",
    "REFERENCE_NOT_FOUND",
    "ACCESS_DENIED",
    "BUSINESS_CONFLICT",
    "BUSINESS_RULE",
    "EVENT_TIME_FUTURE",
]
TargetTable = Literal[
    "fleet_gps_position",
    "fleet_gps_quarantined_position",
    "iot_wheel_measurement",
    "weighing_ticket",
    "hse_incident",
    "hse_inspection",
    "work_order",
    "fuel_issue",
    "vehicle_meter_reading",
    # Événements de mission et notes d'atelier rejoués (P12-11, migration 0120).
    "mission_event",
    "work_order_event",
]

# Contrats d'entrée versionnés. GPS : adaptateur choisi côté serveur (gps_payload_adapters.py).
GPS_CONTRACT = ("minefleet-json-v1", 1)
TPMS_CONTRACT = ("tpms-message", 1)

_INSERT = text(
    "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, source_ref, device_ref, contract_id,"
    " contract_version, source_recorded_at, received_at, status, reason_code, dedup_key, payload_digest,"
    " target_table, target_id, watermark_at, late) VALUES (:tenant_id, :site_id, :flow, 'HTTP', :source_ref,"
    " :device_ref, :contract_id, :contract_version, :source_recorded_at, :received_at, :status, :reason_code,"
    " :dedup_key, :payload_digest, :target_table, :target_id, :watermark_at, :late)"
)


def bytes_digest(payload: bytes) -> str:
    """Empreinte des octets reçus, pour un message qui n'a pas pu être décodé."""
    return hashlib.sha256(payload).hexdigest()


def canonical_digest(fields: dict[str, object]) -> str:
    """Empreinte du contenu normalisé : insensible à l'ordre des clés et aux espaces du transport."""
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class IngestionTrace:
    """Issue d'un message, remplie au fil de la chaîne d'ingestion puis écrite une seule fois."""

    flow: Flow
    tenant_id: uuid.UUID
    received_at: datetime
    payload_digest: str
    site_id: uuid.UUID | None = None
    source_ref: uuid.UUID | None = None
    device_ref: str | None = None
    source_recorded_at: datetime | None = None
    dedup_key: str | None = None
    status: Status | None = None
    reason: Reason | None = None
    target_table: TargetTable | None = None
    target_id: uuid.UUID | None = None
    # Saisies terrain (0119) : contrat propre à la saisie, repère des tardifs observé à l'acceptation.
    contract: tuple[str, int] | None = None
    watermark_at: datetime | None = None
    late: bool | None = None
    written: bool = False

    def outcome(
        self,
        status: Status,
        reason: Reason | None = None,
        *,
        target_table: TargetTable | None = None,
        target_id: uuid.UUID | None = None,
    ) -> None:
        self.status, self.reason = status, reason
        self.target_table, self.target_id = (target_table, target_id) if target_id else (None, None)

    def _params(self) -> dict[str, object]:
        if self.contract is not None:
            contract_id, contract_version = self.contract
        else:
            contract_id, contract_version = GPS_CONTRACT if self.flow == "GPS_TRACKER" else TPMS_CONTRACT
        status = self.status or "REJECTED"
        # Un refus sans motif classé ne doit pas exister ; par prudence il est noté comme source inactive.
        reason = self.reason if status != "ACCEPTED" else None
        if status != "ACCEPTED" and reason is None:
            reason = "SOURCE_INACTIVE"
        return {
            "tenant_id": self.tenant_id,
            "site_id": self.site_id,
            "flow": self.flow,
            "source_ref": self.source_ref,
            "device_ref": self.device_ref,
            "contract_id": contract_id,
            "contract_version": contract_version,
            "source_recorded_at": (
                self.source_recorded_at.astimezone(UTC) if self.source_recorded_at is not None else None
            ),
            "received_at": self.received_at,
            "status": status,
            "reason_code": reason,
            "dedup_key": self.dedup_key,
            "payload_digest": self.payload_digest,
            "target_table": self.target_table,
            "target_id": self.target_id,
            "watermark_at": self.watermark_at,
            "late": self.late,
        }

    def write(self, db: Session) -> None:
        """Écrire dans la transaction de `db` (contexte société déjà posé) ; une seule fois par message."""
        if self.written:
            return
        db.execute(_INSERT, self._params())
        self.written = True

    def write_detached(self, contextualize: Callable[[Session], None]) -> None:
        """Écrire dans une transaction dédiée, qui survit à l'annulation de la requête ; ne lève jamais."""
        if self.written:
            return
        try:
            with new_detached_session() as journal_db:
                # Le contexte société est posé par l'appelant authentifié (règle d'architecture ADR-002).
                contextualize(journal_db)
                self.write(journal_db)
                journal_db.commit()
        except Exception as exc:  # noqa: BLE001 — trace best-effort, réponse inchangée
            self.written = False
            logger.error(
                "ingestion_journal_write_failed",
                extra={
                    "tenant_id": str(self.tenant_id),
                    "flow": self.flow,
                    "status": self.status or "REJECTED",
                    "reason_code": self.reason,
                    "error_type": type(exc).__name__,
                },
            )


def accepted_digest(db: Session, trace: IngestionTrace) -> str | None:
    """Empreinte du message déjà accepté sous la même clé de déduplication et la même source, s'il existe."""
    if trace.dedup_key is None:
        return None
    return db.execute(
        text(
            "SELECT payload_digest FROM ingestion_journal WHERE tenant_id = :t AND flow = :f"
            " AND source_ref IS NOT DISTINCT FROM :s AND dedup_key = :k AND status = 'ACCEPTED'"
            " ORDER BY received_at LIMIT 1"
        ),
        {"t": trace.tenant_id, "f": trace.flow, "s": trace.source_ref, "k": trace.dedup_key},
    ).scalar_one_or_none()
