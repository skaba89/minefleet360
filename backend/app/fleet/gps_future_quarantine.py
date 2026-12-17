"""Quarantaine de l'horodatage GPS futur : parking tracé hors rétention (0094).

Le contrat (`valid_gps_position`) refuse un point de plus de deux minutes
dans le futur : il n'entre ni dans `fleet_gps_position` (rétention des
positions), ni dans les alertes, ni dans les métriques de fraîchetté. Ce
module ajoute la trace qui manquait à ce rejet silencieux : la position
refusée est copiée dans `fleet_gps_quarantined_position` (PENDING),
inspectable par l'exploitation qui peut la rejeter motivé (DISCARDED).
Les deux horodatages restent stockés tels quels, jamais corrigés. La purge
de la quarantaine suivra la décision de rétention du ledger brut (§1.5,
avis juriste requis) : aucun cycle automatique ici.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.fleet.gps_contract import FUTURE_WINDOW, GpsPosition
from app.fleet.gps_live_schemas import QuarantineOut
from app.fleet.gps_models import FleetGpsQuarantinedPosition


def is_future_outside_window(position: GpsPosition, *, received_at: datetime) -> bool:
    """Vrai quand le point sera refusé par le contrat pour cause d'horodatage
    futur : la fenêtre est exactement celle de `valid_gps_position`."""
    return position.recorded_at.astimezone(UTC) > received_at.astimezone(UTC) + FUTURE_WINDOW


def quarantine_future_position(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    site_id: uuid.UUID,
    position: GpsPosition,
    received_at: datetime,
) -> uuid.UUID | None:
    """Copier le point refusé dans la quarantaine ; idempotent par rejeu.

    La contrainte unique (tenant, device, recorded_at) fait qu'un rejeu du
    même point n'ajoute rien. La séquence anti-rejeu du traceur n'est pas
    avancée : le refus contractuel reste inchangé (409), la quarantaine est
    une trace en plus, jamais un remplacement du contrat.

    Renvoie l'identifiant de la ligne de quarantaine, nouvelle ou déjà présente (journal d'ingestion).
    """
    statement = (
        insert(FleetGpsQuarantinedPosition)
        .values(
            tenant_id=tenant_id,
            vehicle_id=position.vehicle_id,
            site_id=site_id,
            device_id=position.device_id,
            latitude=position.latitude,
            longitude=position.longitude,
            speed_kmh=position.speed_kmh,
            accuracy_m=position.accuracy_m,
            heading_deg=position.heading_deg,
            recorded_at=position.recorded_at,
            received_at=received_at,
        )
        .on_conflict_do_nothing(constraint="uq_fgpq_device_time")
        .returning(FleetGpsQuarantinedPosition.gps_quarantine_id)
    )
    inserted = db.execute(statement).scalar_one_or_none()
    if inserted is not None:
        return inserted
    return db.execute(
        text(
            "SELECT gps_quarantine_id FROM fleet_gps_quarantined_position"
            " WHERE tenant_id = :t AND device_id = :d AND recorded_at = :r"
        ),
        {"t": tenant_id, "d": position.device_id, "r": position.recorded_at},
    ).scalar_one_or_none()


def _require_manage(auth: Authorized) -> None:
    scope = evaluate(auth.principal, "fleet.gps.manage")
    if auth.principal.tenant_kind != "CUSTOMER" or scope is None:
        raise AppError("PERMISSION_DENIED")
    if auth.principal.mfa_enrollment_pending:
        raise AppError("MFA_ENROLLMENT_REQUIRED")


def _vehicle(auth: Authorized, vehicle_id: uuid.UUID) -> None:
    """Le véhicule doit appartenir au tenant ET à un site de la portée ; sinon 404.

    P10-A : la portée de site n'était pas vérifiée — un OPS_MANAGER habilité sur un autre site
    lisait les positions mises en quarantaine (coordonnées, traceur) d'un véhicule hors de son
    site et pouvait les rejeter (étape 3, MATRICE_RBAC §1.1.6).
    """
    site_id = auth.db.execute(
        text("SELECT site_id FROM vehicle WHERE tenant_id = :t AND vehicle_id = :v"),
        {"t": auth.tenant_id, "v": vehicle_id},
    ).scalar_one_or_none()
    scope = evaluate(auth.principal, "fleet.gps.manage")
    if site_id is None or scope is None or not scope.covers_site(site_id):
        raise AppError("NOT_FOUND")


def list_vehicle_quarantine(
    auth: Authorized, *, vehicle_id: uuid.UUID, limit: int = 50, pending_only: bool = False
) -> list[QuarantineOut]:
    """Quarantaine d'un véhicule, la plus récente d'abord (tous statuts) : la
    trace des refus reste visible après décision."""
    _require_manage(auth)
    _vehicle(auth, vehicle_id)
    rows = auth.db.execute(
        text(
            "SELECT gps_quarantine_id, device_id, latitude, longitude, speed_kmh,"
            " accuracy_m, heading_deg, recorded_at, received_at, status, discard_reason"
            " FROM fleet_gps_quarantined_position"
            " WHERE tenant_id = :t AND vehicle_id = :v AND (NOT :pending_only OR status = 'PENDING')"
            " ORDER BY received_at DESC, gps_quarantine_id DESC LIMIT :limit"
        ),
        {"t": auth.tenant_id, "v": vehicle_id, "limit": limit, "pending_only": pending_only},
    ).all()
    return [
        QuarantineOut(
            quarantine_id=r.gps_quarantine_id,
            device_id=r.device_id,
            latitude=r.latitude,
            longitude=r.longitude,
            speed_kmh=r.speed_kmh,
            accuracy_m=r.accuracy_m,
            heading_deg=r.heading_deg,
            recorded_at=r.recorded_at,
            received_at=r.received_at,
            status=r.status,
            discard_reason=r.discard_reason,
        )
        for r in rows
    ]


def get_quarantined_position(
    auth: Authorized, *, vehicle_id: uuid.UUID, quarantine_id: uuid.UUID
) -> FleetGpsQuarantinedPosition:
    """Relecture d'une entrée (après décision ou pour la liste) ; 404 sinon."""
    _require_manage(auth)
    _vehicle(auth, vehicle_id)
    row = (
        auth.db.query(FleetGpsQuarantinedPosition)
        .filter(
            FleetGpsQuarantinedPosition.tenant_id == auth.tenant_id,
            FleetGpsQuarantinedPosition.vehicle_id == vehicle_id,
            FleetGpsQuarantinedPosition.gps_quarantine_id == quarantine_id,
        )
        .one_or_none()
    )
    if row is None:
        raise AppError("NOT_FOUND")
    return row


def discard_quarantined_position(
    auth: Authorized,
    *,
    vehicle_id: uuid.UUID,
    quarantine_id: uuid.UUID,
    reason: str,
) -> uuid.UUID:
    """Rejeter motivé une entrée PENDING ; le refus reste trace (DISCARDED).

    L'UPDATE conditionnel est la garde de concurrence : une décision
    concurrente gagne, la seconde lève CONFLICT. La purge hors produit (§1.5)
    n'est pas simulée ici : la ligne reste, purgée plus tard selon la
    politique de rétention décidée."""
    _require_manage(auth)
    _vehicle(auth, vehicle_id)
    reason = reason.strip()
    if not 1 <= len(reason) <= 500 or chr(0) in reason:
        raise AppError("VALIDATION_ERROR")
    discarded: uuid.UUID | None = auth.db.execute(
        text(
            "UPDATE fleet_gps_quarantined_position"
            " SET status = 'DISCARDED', discarded_by = :actor, discarded_at = now(),"
            " discard_reason = :reason"
            " WHERE tenant_id = :t AND vehicle_id = :v AND gps_quarantine_id = :q"
            " AND status = 'PENDING'"
            " RETURNING gps_quarantine_id"
        ),
        {
            "t": auth.tenant_id,
            "v": vehicle_id,
            "q": quarantine_id,
            "actor": auth.user_id,
            "reason": reason,
        },
    ).scalar_one_or_none()
    if discarded is None:
        row = auth.db.execute(
            text(
                "SELECT 1 FROM fleet_gps_quarantined_position"
                " WHERE tenant_id = :t AND vehicle_id = :v AND gps_quarantine_id = :q"
            ),
            {"t": auth.tenant_id, "v": vehicle_id, "q": quarantine_id},
        ).one_or_none()
        if row is None:
            raise AppError("NOT_FOUND")
        raise AppError("CONFLICT")
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action="gps.quarantine.discard",
        entity_type="fleet_gps_quarantined_position",
        entity_id=discarded,
        site_id=None,
        actor_user_id=auth.user_id,
        after={"vehicle_id": str(vehicle_id), "status": "DISCARDED"},
    )
    return discarded
