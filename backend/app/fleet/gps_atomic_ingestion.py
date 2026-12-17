"""Réception interne atomique : séquence et position dans la même sauvegarde SQL.

L'identité du tenant et du site vient exclusivement d'une passerelle fiable.
Aucun endpoint public n'est exposé par ce module.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import new_detached_session
from app.core.tenancy import set_tenant_context
from app.fleet.gps_binding_lookup import resolve_gps_binding
from app.fleet.gps_contract import GpsPosition, valid_gps_position
from app.fleet.gps_future_quarantine import is_future_outside_window, quarantine_future_position
from app.fleet.gps_ingestion_preflight import preflight_gps_ingestion
from app.fleet.gps_position_write import persist_validated_gps_position
from app.fleet.gps_sequence import advance_gps_sequence
from app.ingestion.journal import IngestionTrace, Reason, accepted_digest

logger = logging.getLogger("minefleet.gps")


class _RejectGpsPosition(Exception):
    """Annuler le savepoint quand le point n'est pas inséré."""

    def __init__(self, stage: str) -> None:
        super().__init__(stage)
        self.stage = stage


def _preflight_reason(
    db: Session, *, tenant_id: uuid.UUID, site_id: uuid.UUID, position: GpsPosition, received_at: datetime
) -> Reason:
    """Motif normalisé d'un refus de prévalidation, pour le journal seulement (chemin de refus)."""
    if position.recorded_at.astimezone(UTC) < received_at.astimezone(UTC) - timedelta(hours=24):
        return "TIMESTAMP_TOO_OLD"
    if not valid_gps_position(position, received_at=received_at):
        return "POSITION_INVALID"
    binding = resolve_gps_binding(
        db,
        tenant_id=tenant_id,
        vehicle_id=position.vehicle_id,
        site_id=site_id,
        device_id=position.device_id,
        recorded_at=received_at,
    )
    if binding is not None and binding.revoked_at is None and position.recorded_at < binding.active_from:
        return "BEFORE_BINDING_ACTIVATION"
    return "SOURCE_INACTIVE"


def _classify_sequence_refusal(
    db: Session, trace: IngestionTrace, *, tenant_id: uuid.UUID, binding_id: uuid.UUID, sequence: int
) -> None:
    """Séquence non avancée : rejeu identique (doublon), rejeu divergent ou point hors ordre."""
    last = db.execute(
        text(
            "SELECT last_sequence FROM fleet_gps_device_sequence"
            " WHERE tenant_id = :t AND gps_device_binding_id = :b"
        ),
        {"t": tenant_id, "b": binding_id},
    ).scalar_one_or_none()
    previous = accepted_digest(db, trace)
    if previous is not None:
        if previous == trace.payload_digest:
            trace.outcome("DUPLICATE", "DUPLICATE_SEQUENCE")
        else:
            trace.outcome("REJECTED", "DUPLICATE_CONFLICT")
    elif last is not None and sequence == last:
        # Accepté avant la mise en service du journal : même séquence, contenu non comparable.
        trace.outcome("DUPLICATE", "DUPLICATE_SEQUENCE")
    else:
        trace.outcome("REJECTED", "SEQUENCE_OUT_OF_ORDER")


def ingest_gps_atomically(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    site_id: uuid.UUID,
    position: GpsPosition,
    supplied_secret: str,
    received_at: datetime,
    sequence: int,
    trace: IngestionTrace | None = None,
) -> bool:
    """Refuser un rejeu ou doublon sans avancer le compteur en base.

    L'appelant reste responsable du commit/rollback de la transaction externe. `trace` (facultatif) reçoit
    l'issue pour le journal d'ingestion ; seule la quarantaine l'écrit ici, dans sa propre transaction.
    """
    if is_future_outside_window(position, received_at=received_at):
        # §1.3 « Horodatage futur » : le contrat (preflight/valid_gps_position)
        # va refuser ce point (409, hors rétention). La quarantaine (0094) trace
        # le refus pour l'exploitation, dans une transaction dédiée : le
        # rollback du refus ne l'annule pas et une panne de trace ne masque
        # jamais le refus contractuel. La séquence anti-rejeu n'avance pas.
        try:
            # Pool distinct : la requête détient déjà sa connexion (voir new_detached_session).
            with new_detached_session() as quarantine_db:
                set_tenant_context(quarantine_db, tenant_id)
                quarantine_id = quarantine_future_position(
                    quarantine_db,
                    tenant_id=tenant_id,
                    site_id=site_id,
                    position=position,
                    received_at=received_at,
                )
                if trace is not None:
                    # Journal et quarantaine dans la même transaction : l'un ne survit pas sans l'autre.
                    trace.outcome(
                        "QUARANTINED",
                        "TIMESTAMP_FUTURE",
                        target_table="fleet_gps_quarantined_position",
                        target_id=quarantine_id,
                    )
                    trace.write(quarantine_db)
                quarantine_db.commit()
        except Exception as exc:  # noqa: BLE001 — trace best-effort, refus inchangé
            if trace is not None:
                # Quarantaine perdue : le refus reste journalisé par l'appelant, sans lien.
                trace.outcome("REJECTED", "TIMESTAMP_FUTURE")
                trace.written = False
            # Sans cette ligne, l'exploitation croirait n'avoir reçu aucun point futur. Ni coordonnées,
            # ni message SQL (il peut citer les valeurs) : type d'erreur et identifiants seulement.
            logger.error(
                "gps_quarantine_write_failed",
                extra={
                    "tenant_id": str(tenant_id),
                    "vehicle_id": str(position.vehicle_id),
                    "error_type": type(exc).__name__,
                },
            )
        return False
    if not preflight_gps_ingestion(
        db,
        tenant_id=tenant_id,
        site_id=site_id,
        position=position,
        supplied_secret=supplied_secret,
        received_at=received_at,
    ):
        if trace is not None:
            trace.outcome(
                "REJECTED",
                _preflight_reason(
                    db, tenant_id=tenant_id, site_id=site_id, position=position, received_at=received_at
                ),
            )
        return False
    binding = resolve_gps_binding(
        db,
        tenant_id=tenant_id,
        vehicle_id=position.vehicle_id,
        site_id=site_id,
        device_id=position.device_id,
        recorded_at=received_at,
    )
    if binding is None or binding.revoked_at is not None:
        if trace is not None:
            trace.outcome("REJECTED", "SOURCE_INACTIVE")
        return False
    try:
        with db.begin_nested():
            if not advance_gps_sequence(
                db,
                tenant_id=tenant_id,
                binding_id=binding.gps_device_binding_id,
                sequence=sequence,
            ):
                raise _RejectGpsPosition("sequence")
            if not persist_validated_gps_position(
                db,
                tenant_id=tenant_id,
                site_id=site_id,
                position=position,
                supplied_secret=supplied_secret,
                received_at=received_at,
                trace=trace,
            ):
                raise _RejectGpsPosition("position")
    except _RejectGpsPosition as refusal:
        if trace is not None:
            if refusal.stage == "sequence":
                _classify_sequence_refusal(
                    db,
                    trace,
                    tenant_id=tenant_id,
                    binding_id=binding.gps_device_binding_id,
                    sequence=sequence,
                )
            else:
                # Séquence nouvelle mais position déjà stockée au même instant (uq_fgp_device_time).
                trace.outcome("DUPLICATE", "DUPLICATE_DEVICE_TIME")
        return False
    return True
