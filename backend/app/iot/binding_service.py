"""Associations capteur-roue : ouverture, remplacement et clôture, jamais de réécriture du passé.

Les intervalles sont semi-ouverts [valid_from, valid_to[. La base garantit l'absence de chevauchement (0101),
l'unicité de site tant que l'association est ouverte et la clôture unique (0107) ; les contrôles ci-dessous
donnent des refus lisibles. Aucune immobilisation ni décision de sécurité n'en découle.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import func, insert, or_, select

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.core.http import Page, PageParams
from app.fleet.contracts import vehicle_facts
from app.iot.binding_conflicts import has_binding_conflict
from app.iot.binding_schemas import BindingClose, BindingCreate, BindingOut
from app.iot.models import IoTSensor, IoTWheelBinding
from app.iot.service import require_customer, require_provisioning
from app.maintenance.tyre_contracts import mounted_tyre
from app.organization.contracts import active_site_in_scope

# Une ouverture antidatée rattache à l'engin des mesures déjà reçues : l'écart est borné.
MAX_BACKDATING = timedelta(days=7)


def _audit(auth: Authorized, action: str, binding: IoTWheelBinding, reason: str | None = None) -> None:
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action=f"iot.binding.{action}",
        entity_type="iot_wheel_binding",
        entity_id=binding.binding_id,
        site_id=binding.site_id,
        reason=reason,
        after={
            "sensor_id": str(binding.sensor_id),
            "vehicle_id": str(binding.vehicle_id),
            "position_code": binding.position_code,
            "valid_from": binding.valid_from.isoformat(),
            "valid_to": binding.valid_to.isoformat() if binding.valid_to else None,
        },
    )


def _close(auth: Authorized, binding: IoTWheelBinding, valid_to: datetime, reason: str) -> None:
    binding.valid_to = valid_to
    binding.closed_at = auth.clock.now()
    binding.closed_by = auth.user_id
    binding.close_reason = reason
    auth.db.flush()
    _audit(auth, "close", binding, reason)


def _out(auth: Authorized, bindings: Sequence[IoTWheelBinding]) -> list[BindingOut]:
    """Le numéro de parc reste lisible même si l'engin a changé de site depuis."""
    vehicles = vehicle_facts(auth.db, [binding.vehicle_id for binding in bindings])
    return [
        BindingOut(
            **{
                name: getattr(binding, name)
                for name in BindingOut.model_fields
                if name != "vehicle_fleet_number"
            },
            vehicle_fleet_number=vehicles[binding.vehicle_id].fleet_number,
        )
        for binding in bindings
    ]


def list_bindings(
    auth: Authorized,
    page: PageParams,
    *,
    sensor_id: UUID | None,
    vehicle_id: UUID | None,
    at: datetime | None,
) -> Page[BindingOut]:
    query = select(IoTWheelBinding).where(IoTWheelBinding.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(IoTWheelBinding.site_id.in_(auth.scope.site_ids))
    if sensor_id is not None:
        query = query.where(IoTWheelBinding.sensor_id == sensor_id)
    if vehicle_id is not None:
        query = query.where(IoTWheelBinding.vehicle_id == vehicle_id)
    if at is not None:
        query = query.where(
            IoTWheelBinding.valid_from <= at,
            or_(IoTWheelBinding.valid_to.is_(None), IoTWheelBinding.valid_to > at),
        )
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(IoTWheelBinding.valid_from.desc(), IoTWheelBinding.binding_id)
        .offset(page.offset)
        .limit(page.page_size)
    ).all()
    return Page(
        items=_out(auth, rows),
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


def open_binding(auth: Authorized, body: BindingCreate) -> BindingOut:
    require_customer(auth)
    sensor = auth.db.scalar(
        select(IoTSensor).where(IoTSensor.tenant_id == auth.tenant_id, IoTSensor.sensor_id == body.sensor_id)
    )
    if sensor is None or not auth.scope.covers_site(sensor.site_id):
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "sensor_id"}])
    vehicle = vehicle_facts(auth.db, [body.vehicle_id], lock=True).get(body.vehicle_id)
    if vehicle is None or vehicle.site_id != sensor.site_id or vehicle.status == "RETIRED":
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "vehicle_id"}])
    # Verrou par société : deux ouvertures ou remplacements simultanés passent l'un après l'autre.
    require_provisioning(auth)
    if sensor.status != "REGISTERED":
        raise AppError("CONFLICT", message_fr="Ce capteur n'est plus en service.")
    if active_site_in_scope(auth.db, auth.scope, sensor.site_id) is None:
        raise AppError("CONFLICT", message_fr="Le site du capteur n'est pas actif.")
    now = auth.clock.now()
    if body.valid_from > now:
        raise AppError("VALIDATION_ERROR", message_fr="La pose ne peut pas être datée dans le futur.")
    if body.valid_from < now - MAX_BACKDATING:
        raise AppError(
            "VALIDATION_ERROR",
            message_fr=f"La pose ne peut pas dater de plus de {MAX_BACKDATING.days} jours.",
        )
    tyre = mounted_tyre(auth.db, body.vehicle_id, body.position_code)
    if tyre is not None and body.valid_from < tyre.mounted_at:
        raise AppError("CONFLICT", message_fr="Le pneu de cette position a été monté après la date de pose.")
    tyre_id = tyre.tyre_id if tyre else None
    if body.replace:
        same_wheel = (IoTWheelBinding.vehicle_id == body.vehicle_id) & (
            IoTWheelBinding.position_code == body.position_code
        )
        replaced = auth.db.scalars(
            select(IoTWheelBinding)
            .where(
                IoTWheelBinding.tenant_id == auth.tenant_id,
                IoTWheelBinding.valid_to.is_(None),
                IoTWheelBinding.valid_from < body.valid_from,
                or_(
                    IoTWheelBinding.sensor_id == sensor.sensor_id,
                    same_wheel,
                    # Sans pneu suivi, « tyre_id = NULL » désignerait toutes les autres roues.
                    *([IoTWheelBinding.tyre_id == tyre_id] if tyre_id else []),
                ),
            )
            .order_by(IoTWheelBinding.binding_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all()
        for previous in replaced:
            _close(auth, previous, body.valid_from, "REPLACED")
    if has_binding_conflict(
        auth.db,
        tenant_id=auth.tenant_id,
        sensor_id=sensor.sensor_id,
        vehicle_id=body.vehicle_id,
        position_code=body.position_code,
        tyre_id=tyre_id,
        start=body.valid_from,
        end=None,
    ):
        raise AppError(
            "CONFLICT",
            message_fr="Le capteur ou cette position est déjà associé à cette date : clôturez ou remplacez.",
        )
    # INSERT limité aux colonnes autorisées : l'ORM enverrait aussi les colonnes de clôture.
    binding = auth.db.scalars(
        insert(IoTWheelBinding).returning(IoTWheelBinding),
        {
            "tenant_id": auth.tenant_id,
            "site_id": sensor.site_id,
            "sensor_id": sensor.sensor_id,
            "vehicle_id": body.vehicle_id,
            "tyre_id": tyre_id,
            "position_code": body.position_code,
            "valid_from": body.valid_from,
            "created_by": auth.user_id,
        },
    ).one()
    _audit(auth, "open", binding)
    [result] = _out(auth, [binding])
    auth.db.commit()
    return result


def close_binding(auth: Authorized, binding_id: UUID, body: BindingClose) -> BindingOut:
    """Toujours possible, même provisionnement coupé : une association fausse ne doit pas rester ouverte."""
    require_customer(auth)
    binding = auth.db.scalar(
        select(IoTWheelBinding)
        .where(IoTWheelBinding.tenant_id == auth.tenant_id, IoTWheelBinding.binding_id == binding_id)
        .with_for_update()
    )
    if binding is None or not auth.scope.covers_site(binding.site_id):
        raise AppError("NOT_FOUND")
    if binding.valid_to is not None:
        raise AppError("CONFLICT", message_fr="Cette association est déjà close.")
    if body.valid_to > auth.clock.now():
        raise AppError("VALIDATION_ERROR", message_fr="La dépose ne peut pas être datée dans le futur.")
    if body.valid_to <= binding.valid_from:
        raise AppError("VALIDATION_ERROR", message_fr="La dépose doit être postérieure à la pose.")
    _close(auth, binding, body.valid_to, body.reason)
    [result] = _out(auth, [binding])
    auth.db.commit()
    return result


def close_for_dismounted_tyre(auth: Authorized, tyre_id: UUID, at: datetime) -> None:
    """Démontage du pneu : clôture dans la transaction de l'appelant, qui valide ou annule l'ensemble."""
    binding = auth.db.scalar(
        select(IoTWheelBinding)
        .where(
            IoTWheelBinding.tenant_id == auth.tenant_id,
            IoTWheelBinding.tyre_id == tyre_id,
            IoTWheelBinding.valid_to.is_(None),
        )
        .with_for_update()
    )
    if binding is not None:
        _close(auth, binding, max(at, binding.valid_from + timedelta(microseconds=1)), "TYRE_DISMOUNTED")
