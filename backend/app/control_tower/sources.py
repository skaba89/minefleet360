"""Sources de la tour de contrôle : une requête par module, colonnes communes, signaux ouverts seulement.

Chaque requête reprend la règle de lecture de son module (société, sites de la permission d'origine, mesures
physiques pour les roues, masquage du mécanicien) ; aucune donnée n'est recopiée ni transformée en base.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import (
    Boolean,
    ColumnElement,
    DateTime,
    Select,
    String,
    and_,
    case,
    cast,
    column,
    exists,
    func,
    literal,
    null,
    or_,
    select,
    table,
    true,
)
from sqlalchemy.dialects.postgresql import UUID

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, evaluate
from app.control_tower.schemas import SignalCategory, SignalNature, SignalSource
from app.fleet.gps_alert_models import GpsAlert
from app.fleet.gps_models import FleetGpsPosition
from app.fleet.models import Vehicle
from app.fuel.models import FuelPump, FuelPumpAnomalyCase, FuelPumpAnomalyEvent, FuelStockAlert, FuelTank
from app.hse.models import HseIncident
from app.hse.service import OPEN_INCIDENT
from app.iot.models import IoTSensor, IoTWheelMeasurement
from app.maintenance.models import WorkOrder
from app.maintenance.service import TERMINAL, people_visible_sites

_UUID = UUID(as_uuid=True)
# Registres append-only sans modèle ORM (migrations 0098 à 0106) : colonnes lues ici uniquement.
_REVIEW = table(
    "iot_wheel_review_event",
    column("tenant_id", _UUID),
    column("site_id", _UUID),
    column("measurement_id", _UUID),
    column("review_code", String),
)
_DECISION = table(
    "iot_wheel_review_decision",
    column("decision_id", _UUID),
    column("tenant_id", _UUID),
    column("measurement_id", _UUID),
    column("review_code", String),
    column("action", String),
    column("assignee_user_id", _UUID),
    column("assignment_decision_id", _UUID),
    column("recorded_at", DateTime(timezone=True)),
)
_BINDING = table(
    "iot_wheel_binding",
    column("tenant_id", _UUID),
    column("site_id", _UUID),
    column("sensor_id", _UUID),
    column("vehicle_id", _UUID),
    column("valid_from", DateTime(timezone=True)),
    column("valid_to", DateTime(timezone=True)),
)


def _text(value: Any) -> ColumnElement[str]:
    return cast(value, String)


def within(scope: PermissionScope, site: Any) -> ColumnElement[bool]:
    return true() if scope.tenant_wide else site.in_(scope.site_ids)


def _signal(
    source: SignalSource,
    *,
    signal_id: Any,
    code: Any,
    state: Any,
    source_state: Any,
    site_id: Any,
    occurred_at: Any,
    reference: Any = None,
    severity: Any = None,
    vehicle_id: Any = None,
    immobilizing: Any = None,
    responsible_status: Any = "UNTRACKED",
    responsible_id: Any = None,
    provenance: Any = None,
) -> Select[Any]:
    """Colonnes communes et typées, dans un ordre fixe : condition de l'UNION ALL."""

    def typed(value: Any, kind: Any) -> Any:
        if value is None:
            return cast(null(), kind)
        return cast(literal(value) if isinstance(value, str | bool) else value, kind)

    return select(
        _text(literal(source)).label("source"),
        typed(signal_id, String).label("signal_id"),
        typed(code, String).label("code"),
        typed(reference, String).label("reference"),
        typed(severity, String).label("severity"),
        typed(state, String).label("state"),
        typed(source_state, String).label("source_state"),
        site_id.label("site_id"),
        typed(vehicle_id, _UUID).label("vehicle_id"),
        typed(immobilizing, Boolean).label("immobilizing"),
        typed(responsible_status, String).label("responsible_status"),
        typed(responsible_id, _UUID).label("responsible_id"),
        occurred_at.label("occurred_at"),
        typed(provenance, String).label("provenance"),
    )


def _gps(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    # Une alerte terminée mais jamais prise en compte reste à traiter, comme dans l'écran « Alertes GPS ».
    unacknowledged = GpsAlert.acknowledged_at.is_(None)
    return _signal(
        "GPS_ALERT",
        signal_id=GpsAlert.gps_alert_id,
        code=GpsAlert.kind,
        state=case((unacknowledged, "NEW"), else_="IN_PROGRESS"),
        source_state=case(
            (and_(unacknowledged, GpsAlert.closed_at.is_(None)), "ONGOING"),
            (unacknowledged, "ENDED"),
            else_="ACKNOWLEDGED",
        ),
        site_id=GpsAlert.site_id,
        vehicle_id=GpsAlert.vehicle_id,
        occurred_at=GpsAlert.opened_at,
    ).where(
        GpsAlert.tenant_id == auth.tenant_id,
        within(scope, GpsAlert.site_id),
        or_(unacknowledged, GpsAlert.closed_at.is_(None)),
    )


def _wheel(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    event, measure = _REVIEW, IoTWheelMeasurement

    def decisions(alias: Any, *actions: str) -> ColumnElement[bool]:
        return and_(
            alias.c.tenant_id == event.c.tenant_id,
            alias.c.measurement_id == event.c.measurement_id,
            alias.c.review_code == event.c.review_code,
            alias.c.action.in_(actions),
        )

    step, newer, resolved = _DECISION.alias("step"), _DECISION.alias("newer"), _DECISION.alias("resolved")
    qualified, ack = _DECISION.alias("qualified"), _DECISION.alias("ack")
    # Affectation en cours : la seule qu'aucune réaffectation ne remplace (chaîne linéaire, migration 0106).
    current = (
        select(step.c.decision_id, step.c.action, step.c.assignee_user_id)
        .where(
            decisions(step, "ASSIGNED", "REASSIGNED"),
            ~exists().where(
                newer.c.tenant_id == step.c.tenant_id,
                newer.c.assignment_decision_id == step.c.decision_id,
                newer.c.action == "REASSIGNED",
            ),
        )
        .order_by(step.c.recorded_at.desc(), step.c.decision_id)
        .limit(1)
        .correlate(event)
        .lateral("current_assignment")
    )
    acknowledged = exists().where(
        decisions(ack, "ACKNOWLEDGED"),
        or_(
            ack.c.assignment_decision_id == current.c.decision_id,
            # Prise en compte antérieure à 0106 : elle porte sur l'affectation initiale.
            and_(ack.c.assignment_decision_id.is_(None), current.c.action == "ASSIGNED"),
        ),
    )
    was_qualified = exists().where(decisions(qualified, "QUALIFIED"))
    assigned = current.c.decision_id.is_not(None)
    return (
        _signal(
            "WHEEL_REVIEW",
            signal_id=_text(event.c.measurement_id) + ":" + event.c.review_code,
            code=event.c.review_code,
            # Identifiant affiché par le registre IoT : il permet d'y retrouver le capteur à examiner.
            reference=IoTSensor.external_id,
            state=case((or_(assigned, was_qualified), "IN_PROGRESS"), else_="NEW"),
            source_state=case(
                (and_(assigned, acknowledged), "ACKNOWLEDGED"),
                (assigned, "ASSIGNED"),
                (was_qualified, "QUALIFIED"),
                else_="UNREVIEWED",
            ),
            site_id=event.c.site_id,
            vehicle_id=_BINDING.c.vehicle_id,
            responsible_status=case((assigned, "ASSIGNED"), else_="UNASSIGNED"),
            responsible_id=current.c.assignee_user_id,
            occurred_at=measure.measured_at,
            provenance=measure.source_kind,
        )
        .select_from(event)
        .join(
            measure,
            and_(
                measure.tenant_id == event.c.tenant_id,
                measure.measurement_id == event.c.measurement_id,
                measure.site_id == event.c.site_id,
            ),
        )
        .join(
            IoTSensor,
            and_(IoTSensor.tenant_id == measure.tenant_id, IoTSensor.sensor_id == measure.sensor_id),
        )
        # Engin porteur du capteur à l'instant de la mesure ; absent si aucune association ne le couvre.
        .outerjoin(
            _BINDING,
            and_(
                _BINDING.c.tenant_id == measure.tenant_id,
                _BINDING.c.site_id == measure.site_id,
                _BINDING.c.sensor_id == measure.sensor_id,
                _BINDING.c.valid_from <= measure.measured_at,
                or_(_BINDING.c.valid_to.is_(None), _BINDING.c.valid_to > measure.measured_at),
            ),
        )
        .outerjoin(current, true())
        .where(
            event.c.tenant_id == auth.tenant_id,
            within(scope, event.c.site_id),
            measure.source_kind == "PHYSICAL",
            ~exists().where(decisions(resolved, "RESOLVED")),
        )
    )


def _fuel_anomaly(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    case_row, event = FuelPumpAnomalyCase, FuelPumpAnomalyEvent
    latest = (
        select(event.event_type)
        .where(
            event.tenant_id == case_row.tenant_id,
            event.fuel_pump_anomaly_case_id == case_row.fuel_pump_anomaly_case_id,
        )
        .order_by(event.occurred_at.desc(), event.fuel_pump_anomaly_event_id.desc())
        .limit(1)
        .correlate(case_row)
        .scalar_subquery()
    )
    status = func.coalesce(latest, "OPEN")
    return (
        _signal(
            "FUEL_PUMP_ANOMALY",
            signal_id=case_row.fuel_pump_anomaly_case_id,
            code=case_row.qualification_reason,
            reference=FuelPump.code,
            state=case((status == "OPEN", "NEW"), else_="IN_PROGRESS"),
            source_state=status,
            site_id=case_row.site_id,
            occurred_at=case_row.created_at,
        )
        .join(
            FuelPump,
            and_(FuelPump.tenant_id == case_row.tenant_id, FuelPump.fuel_pump_id == case_row.fuel_pump_id),
        )
        .where(case_row.tenant_id == auth.tenant_id, within(scope, case_row.site_id), status != "CLOSED")
    )


def _fuel_stock(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    alert = FuelStockAlert
    unacknowledged = alert.acknowledged_at.is_(None)
    return (
        _signal(
            "FUEL_STOCK_ALERT",
            signal_id=alert.fuel_stock_alert_id,
            code="LOW_STOCK",
            reference=FuelTank.code,
            state=case((unacknowledged, "NEW"), else_="IN_PROGRESS"),
            source_state=case((unacknowledged, "ACTIVE"), else_="ACKNOWLEDGED"),
            site_id=alert.site_id,
            occurred_at=alert.triggered_at,
        )
        .join(
            FuelTank,
            and_(FuelTank.tenant_id == alert.tenant_id, FuelTank.fuel_tank_id == alert.fuel_tank_id),
        )
        .where(alert.tenant_id == auth.tenant_id, within(scope, alert.site_id), alert.resolved_at.is_(None))
    )


def _open_breakdown() -> ColumnElement[bool]:
    return and_(WorkOrder.kind == "CORRECTIVE", WorkOrder.status.not_in(sorted(TERMINAL)))


def _work_order(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    everywhere, sites = people_visible_sites(auth.principal, scope)
    named = true() if everywhere else WorkOrder.site_id.in_(sites)
    return _signal(
        "WORK_ORDER",
        signal_id=WorkOrder.work_order_id,
        code=WorkOrder.symptom_code,
        # Même format que maintenance.service.reference (numéro jamais tronqué au-delà de 6 chiffres).
        reference="OT-" + _padded(WorkOrder.number),
        severity=WorkOrder.priority,
        state=case((WorkOrder.status == "REQUESTED", "NEW"), else_="IN_PROGRESS"),
        source_state=WorkOrder.status,
        site_id=WorkOrder.site_id,
        vehicle_id=WorkOrder.vehicle_id,
        immobilizing=WorkOrder.immobilize,
        responsible_status=case(
            (~named, "HIDDEN"), (WorkOrder.assigned_to.is_(None), "UNASSIGNED"), else_="ASSIGNED"
        ),
        # Masqué en base : le filtre « responsable » ne peut pas révéler ce que le module cache.
        responsible_id=case((named, WorkOrder.assigned_to), else_=None),
        occurred_at=WorkOrder.reported_at,
    ).where(WorkOrder.tenant_id == auth.tenant_id, within(scope, WorkOrder.site_id), _open_breakdown())


def _padded(number: Any) -> ColumnElement[str]:
    digits = _text(number)
    return func.lpad(digits, func.greatest(func.length(digits), 6), "0")


def _immobilized(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    conditions = [
        Vehicle.tenant_id == auth.tenant_id,
        within(scope, Vehicle.site_id),
        Vehicle.status == "IMMOBILIZED",
    ]
    # Une immobilisation portée par un OT que ce lecteur voit déjà n'est pas listée deux fois.
    workshop = readable_scope(auth, "WORK_ORDER")
    if workshop is not None:
        conditions.append(
            ~exists().where(
                WorkOrder.tenant_id == Vehicle.tenant_id,
                WorkOrder.vehicle_id == Vehicle.vehicle_id,
                WorkOrder.immobilized_vehicle.is_(True),
                _open_breakdown(),
                within(workshop, WorkOrder.site_id),
            )
        )
    return _signal(
        "VEHICLE_IMMOBILIZED",
        signal_id=Vehicle.vehicle_id,
        code=Vehicle.status_reason_code,
        state="UNTRACKED",
        source_state=Vehicle.status,
        site_id=Vehicle.site_id,
        vehicle_id=Vehicle.vehicle_id,
        immobilizing=True,
        occurred_at=Vehicle.status_changed_at,
    ).where(*conditions)


def _hse(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    return _signal(
        "HSE_INCIDENT",
        signal_id=HseIncident.hse_incident_id,
        code=HseIncident.category,
        reference="HSE-" + _padded(HseIncident.number),
        severity=HseIncident.severity,
        state=case((HseIncident.status == "REPORTED", "NEW"), else_="IN_PROGRESS"),
        source_state=HseIncident.status,
        site_id=HseIncident.site_id,
        vehicle_id=HseIncident.vehicle_id,
        occurred_at=HseIncident.occurred_at,
    ).where(
        HseIncident.tenant_id == auth.tenant_id,
        within(scope, HseIncident.site_id),
        HseIncident.status.in_(sorted(OPEN_INCIDENT)),
    )


def _gps_fed(auth: Authorized, sites: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    # Les positions sont purgées par la rétention : une alerte conservée prouve aussi une réception.
    return or_(
        exists().where(FleetGpsPosition.tenant_id == auth.tenant_id, sites(FleetGpsPosition.site_id)),
        exists().where(GpsAlert.tenant_id == auth.tenant_id, sites(GpsAlert.site_id)),
    )


def _wheel_fed(auth: Authorized, sites: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    return exists().where(
        IoTWheelMeasurement.tenant_id == auth.tenant_id,
        sites(IoTWheelMeasurement.site_id),
        IoTWheelMeasurement.source_kind == "PHYSICAL",
    )


def _gps_latest(auth: Authorized, site: Any) -> Select[Any]:
    position = FleetGpsPosition
    return (
        select(position.recorded_at)
        .where(position.tenant_id == auth.tenant_id, position.site_id == site)
        .order_by(position.recorded_at.desc())
        .limit(1)
    )


def _wheel_latest(auth: Authorized, site: Any) -> Select[Any]:
    measure = IoTWheelMeasurement
    return (
        select(measure.measured_at)
        .where(
            measure.tenant_id == auth.tenant_id, measure.site_id == site, measure.source_kind == "PHYSICAL"
        )
        .order_by(measure.measured_at.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class SourceSpec:
    source: SignalSource
    category: SignalCategory
    nature: SignalNature
    # Permission de lecture du module d'origine : seule clé d'accès à la source.
    permission: str
    link: str  # {id} : identifiant du signal
    query: Callable[[Authorized, PermissionScope], Select[Any]]
    # Sources automatiques : sans mesure reçue, l'absence de signal ne prouve rien.
    fed: Callable[[Authorized, Callable[[Any], ColumnElement[bool]]], ColumnElement[bool]] | None = None
    # Sources automatiques : date de la dernière mesure d'un site.
    latest: Callable[[Authorized, Any], Select[Any]] | None = None
    # Le module d'origine attribue une criticité à ses enregistrements.
    rated: bool = False


SOURCES: tuple[SourceSpec, ...] = (
    SourceSpec(
        "GPS_ALERT",
        "GEOLOCATION",
        "TECHNICAL_ANOMALY",
        "fleet.gps_alert.read",
        "/flotte-gps/alertes",
        _gps,
        _gps_fed,
        _gps_latest,
    ),
    SourceSpec(
        "WHEEL_REVIEW",
        "WHEEL",
        "TECHNICAL_ANOMALY",
        "iot.registry.read",
        "/iot",
        _wheel,
        _wheel_fed,
        _wheel_latest,
    ),
    SourceSpec(
        "FUEL_PUMP_ANOMALY",
        "FUEL",
        "STATISTICAL_OBSERVATION",
        "fuel.anomaly.read",
        "/carburant",
        _fuel_anomaly,
    ),
    SourceSpec(
        "FUEL_STOCK_ALERT", "FUEL", "STATISTICAL_OBSERVATION", "fuel.stock.read", "/carburant", _fuel_stock
    ),
    SourceSpec(
        "WORK_ORDER",
        "MAINTENANCE",
        "DECLARED_INCIDENT",
        "maintenance.work_order.read",
        "/atelier/{id}",
        _work_order,
        rated=True,
    ),
    SourceSpec(
        "VEHICLE_IMMOBILIZED",
        "MAINTENANCE",
        "DECLARED_STATUS",
        "fleet.vehicle.read",
        "/vehicules/{id}",
        _immobilized,
    ),
    SourceSpec(
        "HSE_INCIDENT", "HSE", "DECLARED_INCIDENT", "hse.incident.read", "/hse/{id}", _hse, rated=True
    ),
)
BY_SOURCE: dict[str, SourceSpec] = {spec.source: spec for spec in SOURCES}


def readable_scope(auth: Authorized, source: SignalSource) -> PermissionScope | None:
    return evaluate(auth.principal, BY_SOURCE[source].permission)
