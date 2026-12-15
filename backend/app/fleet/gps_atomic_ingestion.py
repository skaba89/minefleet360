"""Réception interne atomique : séquence et position dans la même sauvegarde SQL.

L'identité du tenant et du site vient exclusivement d'une passerelle fiable.
Aucun endpoint public n'est exposé par ce module.
"""

import logging
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.core.db import new_detached_session
from app.core.tenancy import set_tenant_context
from app.fleet.gps_binding_lookup import resolve_gps_binding
from app.fleet.gps_contract import GpsPosition
from app.fleet.gps_future_quarantine import is_future_outside_window, quarantine_future_position
from app.fleet.gps_ingestion_preflight import preflight_gps_ingestion
from app.fleet.gps_position_write import persist_validated_gps_position
from app.fleet.gps_sequence import advance_gps_sequence

logger = logging.getLogger("minefleet.gps")


class _RejectGpsPosition(Exception):
    """Annuler le savepoint quand le point n'est pas inséré."""


def ingest_gps_atomically(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    site_id: uuid.UUID,
    position: GpsPosition,
    supplied_secret: str,
    received_at: datetime,
    sequence: int,
) -> bool:
    """Refuser un rejeu ou doublon sans avancer le compteur en base.

    L'appelant reste responsable du commit/rollback de la transaction externe.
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
                quarantine_future_position(
                    quarantine_db,
                    tenant_id=tenant_id,
                    site_id=site_id,
                    position=position,
                    received_at=received_at,
                )
                quarantine_db.commit()
        except Exception as exc:  # noqa: BLE001 — trace best-effort, refus inchangé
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
        return False
    try:
        with db.begin_nested():
            if not advance_gps_sequence(
                db,
                tenant_id=tenant_id,
                binding_id=binding.gps_device_binding_id,
                sequence=sequence,
            ):
                raise _RejectGpsPosition
            if not persist_validated_gps_position(
                db,
                tenant_id=tenant_id,
                site_id=site_id,
                position=position,
                supplied_secret=supplied_secret,
                received_at=received_at,
            ):
                raise _RejectGpsPosition
    except _RejectGpsPosition:
        return False
    return True
