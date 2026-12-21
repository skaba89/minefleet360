"""Sources de la tour de contrôle : une requête par module, colonnes communes, signaux ouverts seulement.

Chaque requête reprend la règle de lecture de son module (société, sites de la permission d'origine, mesures
physiques pour les roues, masquage du mécanicien) ; aucune donnée n'est recopiée ni transformée en base.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    Boolean,
    ColumnElement,
    Date,
    DateTime,
    Integer,
    Interval,
    Numeric,
    Select,
    String,
    and_,
    case,
    cast,
    column,
    exists,
    false,
    func,
    literal,
    null,
    or_,
    select,
    table,
    true,
)
from sqlalchemy.dialects.postgresql import UUID, array
from sqlalchemy.orm import aliased

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, evaluate
from app.control_tower.schemas import SignalCategory, SignalNature, SignalSource
from app.data_quality.service import CHECKS as DATA_QUALITY_CHECKS
from app.fleet.gps_alert_models import GpsAlert
from app.fleet.gps_models import FleetGpsPosition, FleetGpsQuarantinedPosition
from app.fleet.models import Vehicle, VehicleDocument
from app.fuel.models import (
    FuelPump,
    FuelPumpAnomalyAssignment,
    FuelPumpAnomalyCase,
    FuelPumpAnomalyEvent,
    FuelStockAlert,
    FuelTank,
)
from app.hse.models import HseChecklistTemplate, HseCorrectiveAction, HseIncident, HseInspection
from app.hse.service import OPEN_INCIDENT
from app.iot.models import IoTSensor, IoTWheelMeasurement
from app.maintenance.models import WorkOrder
from app.maintenance.preventive_models import MaintenanceDue, MaintenancePlan
from app.maintenance.service import TERMINAL, people_visible_sites
from app.maintenance.tyre_models import Tyre
from app.maintenance.tyre_service import INSPECTION_INTERVAL, PRESSURE_TOLERANCE, TREAD_WARNING_MM
from app.organization.models import Site, Tenant
from app.workforce.models import Driver, DriverLicense, DriverQualification

_UUID = UUID(as_uuid=True)
# Signal : 16 colonnes hétérogènes (Select variadique de SQLAlchemy 2.1), réunies par UNION ALL.
SignalRows = Select[*tuple[Any, ...]]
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
    due_at: Any = None,
    provenance: Any = None,
    target: Any = None,
) -> SignalRows:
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
        typed(due_at, DateTime(timezone=True)).label("due_at"),
        typed(provenance, String).label("provenance"),
        # Enregistrement à ouvrir, quand ce n'est pas le signal lui-même.
        typed(signal_id if target is None else target, String).label("target"),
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
        # Prendre en compte une alerte, c'est s'en charger : le module n'a pas d'autre responsable.
        responsible_status=case((unacknowledged, "UNASSIGNED"), else_="ASSIGNED"),
        responsible_id=GpsAlert.acknowledged_by,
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
    assignment = FuelPumpAnomalyAssignment
    assignee = (
        select(assignment.assignee_user_id)
        .where(
            assignment.tenant_id == case_row.tenant_id,
            assignment.fuel_pump_anomaly_case_id == case_row.fuel_pump_anomaly_case_id,
        )
        .order_by(assignment.assigned_at.desc(), assignment.fuel_pump_anomaly_assignment_id.desc())
        .limit(1)
        .correlate(case_row)
        .scalar_subquery()
    )
    return (
        _signal(
            "FUEL_PUMP_ANOMALY",
            signal_id=case_row.fuel_pump_anomaly_case_id,
            code=case_row.qualification_reason,
            reference=FuelPump.code,
            state=case((status == "OPEN", "NEW"), else_="IN_PROGRESS"),
            source_state=status,
            site_id=case_row.site_id,
            responsible_status=case((assignee.is_(None), "UNASSIGNED"), else_="ASSIGNED"),
            responsible_id=assignee,
            occurred_at=case_row.created_at,
        )
        .join(
            FuelPump,
            and_(FuelPump.tenant_id == case_row.tenant_id, FuelPump.fuel_pump_id == case_row.fuel_pump_id),
        )
        .where(case_row.tenant_id == auth.tenant_id, within(scope, case_row.site_id), status != "CLOSED")
    )


_DQ_ANOMALY = table(
    "data_quality_anomaly",
    column("data_quality_anomaly_id", _UUID),
    column("tenant_id", _UUID),
    column("site_id", _UUID),
    column("check_code", String),
    column("reference", String),
    column("detected_at", DateTime(timezone=True)),
)
_DQ_EVENT = table(
    "data_quality_anomaly_event",
    column("tenant_id", _UUID),
    column("data_quality_anomaly_id", _UUID),
    column("seq", Integer),
    column("status", String),
    column("assignee_user_id", _UUID),
)


def _data_quality(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Anomalies de qualité suivies non closes (P9-08), avec la règle de lecture du module qualité : le
    compte lit aussi le module du contrôle sur le site de l'anomalie (`data_quality.anomalies`)."""
    anomaly, event = _DQ_ANOMALY, _DQ_EVENT
    latest = (
        select(event.c.seq, event.c.status, event.c.assignee_user_id)
        .where(
            event.c.tenant_id == anomaly.c.tenant_id,
            event.c.data_quality_anomaly_id == anomaly.c.data_quality_anomaly_id,
        )
        .order_by(event.c.seq.desc())
        .limit(1)
        .lateral("latest")
    )
    readable = []
    for check in DATA_QUALITY_CHECKS:
        module = evaluate(auth.principal, check.permission)
        if module is None:
            continue
        sites = within(module, anomaly.c.site_id)
        readable.append(and_(anomaly.c.check_code == check.code, sites))
    return (
        _signal(
            "DATA_QUALITY_ANOMALY",
            signal_id=anomaly.c.data_quality_anomaly_id,
            code=anomaly.c.check_code,
            reference=anomaly.c.reference,
            state=case((latest.c.status == "OPEN", "NEW"), else_="IN_PROGRESS"),
            source_state=latest.c.status,
            site_id=anomaly.c.site_id,
            responsible_status=case((latest.c.assignee_user_id.is_(None), "UNASSIGNED"), else_="ASSIGNED"),
            responsible_id=latest.c.assignee_user_id,
            occurred_at=anomaly.c.detected_at,
        )
        .select_from(anomaly)
        .join(latest, true())
        .where(
            anomaly.c.tenant_id == auth.tenant_id,
            within(scope, anomaly.c.site_id),
            latest.c.status.in_(("OPEN", "IN_PROGRESS")),
            or_(false(), *readable),
        )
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
            responsible_status=case((unacknowledged, "UNASSIGNED"), else_="ASSIGNED"),
            responsible_id=alert.acknowledged_by,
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
        due_at=WorkOrder.expected_ready_at,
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


def _maintenance_due(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Échéances enregistrées par l'atelier et non soldées ; rien n'est recalculé ici."""
    due = MaintenanceDue
    return (
        _signal(
            "MAINTENANCE_DUE",
            signal_id=due.maintenance_due_id,
            code=due.trigger_kind,
            reference=MaintenancePlan.code,
            state=case((due.status == "DUE", "NEW"), else_="IN_PROGRESS"),
            source_state=due.status,
            site_id=Vehicle.site_id,
            vehicle_id=due.vehicle_id,
            occurred_at=due.created_at,
            # Échéance au compteur : pas de date.
            due_at=_day_after(due.due_on),
        )
        .join(Vehicle, and_(Vehicle.tenant_id == due.tenant_id, Vehicle.vehicle_id == due.vehicle_id))
        .join(Site, and_(Site.tenant_id == Vehicle.tenant_id, Site.site_id == Vehicle.site_id))
        .join(Tenant, Tenant.tenant_id == Site.tenant_id)
        .join(
            MaintenancePlan,
            and_(
                MaintenancePlan.tenant_id == due.tenant_id,
                MaintenancePlan.maintenance_plan_id == due.maintenance_plan_id,
            ),
        )
        .where(
            due.tenant_id == auth.tenant_id,
            within(scope, Vehicle.site_id),
            due.status.in_(("DUE", "SCHEDULED")),
        )
    )


def _tyre(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Même calcul que `tyre_service.alerts_for` (test d'équivalence) : un signal par pneu et par alerte."""
    tread, pressure, nominal = Tyre.last_tread_mm, Tyre.last_pressure_kpa, Tyre.nominal_pressure_kpa
    # GREATEST ignore les NULL : pneu monté mais jamais contrôlé.
    checked_at = func.greatest(Tyre.mounted_at, Tyre.last_inspected_at)
    overdue_at = checked_at + cast(literal(INSPECTION_INTERVAL), Interval)
    alerts = func.array_remove(
        cast(
            array(
                [
                    case(
                        (tread <= Tyre.scrap_tread_mm, "TREAD_AT_LIMIT"),
                        (tread <= Tyre.scrap_tread_mm + TREAD_WARNING_MM, "TREAD_LOW"),
                    ),
                    case(
                        (
                            and_(
                                nominal > 0,
                                func.abs(cast(pressure - nominal, Numeric)) > nominal * PRESSURE_TOLERANCE,
                            ),
                            "PRESSURE_DEVIATION",
                        )
                    ),
                    case(
                        (
                            and_(
                                Tyre.status == "MOUNTED",
                                Tyre.mounted_at.is_not(None),
                                overdue_at < auth.clock.now(),
                            ),
                            "INSPECTION_OVERDUE",
                        )
                    ),
                ]
            ),
            ARRAY(String),
        ),
        null(),
    )
    alert = func.unnest(alerts).table_valued("code").render_derived().lateral("alert")
    return (
        _signal(
            "TYRE_ALERT",
            signal_id=_text(Tyre.tyre_id) + ":" + alert.c.code,
            code=alert.c.code,
            reference=Tyre.serial_number,
            state="UNTRACKED",
            source_state=Tyre.status,
            site_id=Tyre.site_id,
            vehicle_id=Tyre.vehicle_id,
            # Contrôle dépassé : instant du dépassement ; sinon dernier contrôle, montage ou création connu.
            occurred_at=case(
                (alert.c.code == "INSPECTION_OVERDUE", overdue_at),
                else_=func.coalesce(Tyre.last_inspected_at, Tyre.mounted_at, Tyre.created_at),
            ),
            due_at=case((alert.c.code == "INSPECTION_OVERDUE", overdue_at)),
            target=Tyre.tyre_id,
        )
        .select_from(Tyre)
        .join(alert, true())
        .where(Tyre.tenant_id == auth.tenant_id, within(scope, Tyre.site_id), Tyre.status != "SCRAPPED")
    )


def _site_zone() -> ColumnElement[str]:
    return func.coalesce(Site.timezone, Tenant.default_timezone)


def _site_today(now: datetime) -> ColumnElement[Any]:
    """Date locale du site : même règle que `organization.contracts.local_date`."""
    return cast(func.timezone(_site_zone(), cast(literal(now), DateTime(timezone=True))), Date)


def _day_after(day: Any) -> ColumnElement[Any]:
    """Début, à l'heure du site, du premier jour de dépassement."""
    return func.timezone(_site_zone(), cast(day + 1, DateTime()))


def _document(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Documents échus d'engins en service, sans document du même type en vigueur aujourd'hui."""
    document, newer = VehicleDocument, aliased(VehicleDocument)
    today = _site_today(auth.clock.now())
    renewed = exists().where(
        newer.tenant_id == document.tenant_id,
        newer.vehicle_id == document.vehicle_id,
        newer.doc_type == document.doc_type,
        newer.status == "VALID",
        or_(newer.valid_until.is_(None), newer.valid_until >= today),
        or_(newer.valid_from.is_(None), newer.valid_from <= today),
    )
    return (
        _signal(
            "VEHICLE_DOCUMENT",
            signal_id=document.vehicle_document_id,
            code=document.doc_type,
            reference=document.reference,
            state="UNTRACKED",
            source_state="EXPIRED",
            site_id=Vehicle.site_id,
            vehicle_id=document.vehicle_id,
            occurred_at=_day_after(document.valid_until),
            due_at=_day_after(document.valid_until),
            target=document.vehicle_id,
        )
        .join(
            Vehicle,
            and_(Vehicle.tenant_id == document.tenant_id, Vehicle.vehicle_id == document.vehicle_id),
        )
        .join(Site, and_(Site.tenant_id == Vehicle.tenant_id, Site.site_id == Vehicle.site_id))
        .join(Tenant, Tenant.tenant_id == Site.tenant_id)
        .where(
            document.tenant_id == auth.tenant_id,
            within(scope, Vehicle.site_id),
            document.status == "VALID",
            document.valid_until < today,
            Vehicle.status != "RETIRED",
            ~renewed,
        )
    )


def _hse_action(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Actions correctives en retard au sens du module HSE : non réalisées, échéance locale dépassée."""
    action, incident, inspection = HseCorrectiveAction, HseIncident, HseInspection
    return (
        _signal(
            "HSE_ACTION",
            signal_id=action.hse_corrective_action_id,
            code="ACTION_OVERDUE",
            reference=func.coalesce(
                "HSE-" + _padded(incident.number),
                "INS-" + _padded(inspection.number),
            ),
            state="UNTRACKED",
            source_state=action.status,
            site_id=action.site_id,
            vehicle_id=func.coalesce(incident.vehicle_id, inspection.vehicle_id),
            responsible_status="ASSIGNED",
            responsible_id=action.owner_user_id,
            occurred_at=_day_after(action.due_date),
            due_at=_day_after(action.due_date),
            target=func.coalesce(
                _text(action.hse_incident_id), "inspections/" + _text(action.hse_inspection_id)
            ),
        )
        .select_from(action)
        .join(Site, and_(Site.tenant_id == action.tenant_id, Site.site_id == action.site_id))
        .join(Tenant, Tenant.tenant_id == Site.tenant_id)
        .outerjoin(
            incident,
            and_(incident.tenant_id == action.tenant_id, incident.hse_incident_id == action.hse_incident_id),
        )
        .outerjoin(
            inspection,
            and_(
                inspection.tenant_id == action.tenant_id,
                inspection.hse_inspection_id == action.hse_inspection_id,
            ),
        )
        .where(
            action.tenant_id == auth.tenant_id,
            within(scope, action.site_id),
            action.status == "OPEN",
            action.due_date < _site_today(auth.clock.now()),
        )
    )


def _expired_for_driver(
    auth: Authorized,
    scope: PermissionScope,
    source: SignalSource,
    record: type[DriverLicense] | type[DriverQualification],
    *,
    record_id: Any,
    code: Any,
    until: Any,
    renewed: ColumnElement[bool],
) -> Select[Any]:
    """Titre échu d'un conducteur en poste. Matricule seul : ni nom, ni numéro de permis."""
    return (
        _signal(
            source,
            signal_id=record_id,
            code=code,
            reference=Driver.employee_number,
            state="UNTRACKED",
            source_state="EXPIRED",
            site_id=Driver.site_id,
            occurred_at=_day_after(until),
            due_at=_day_after(until),
            target=Driver.driver_id,
        )
        .select_from(record)
        .join(Driver, and_(Driver.tenant_id == record.tenant_id, Driver.driver_id == record.driver_id))
        .join(Site, and_(Site.tenant_id == Driver.tenant_id, Site.site_id == Driver.site_id))
        .join(Tenant, Tenant.tenant_id == Site.tenant_id)
        .where(
            record.tenant_id == auth.tenant_id,
            within(scope, Driver.site_id),
            record.status == "VALID",
            until < _site_today(auth.clock.now()),
            Driver.status != "INACTIVE",
            ~renewed,
        )
    )


def _driver_license(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Comme `workforce.expirations` : seule l'échéance la plus lointaine d'une catégorie compte."""
    held, newer = DriverLicense, aliased(DriverLicense)
    renewed = exists().where(
        newer.tenant_id == held.tenant_id,
        newer.driver_id == held.driver_id,
        newer.category_code == held.category_code,
        newer.status == "VALID",
        newer.expiry_date > held.expiry_date,
    )
    return _expired_for_driver(
        auth,
        scope,
        "DRIVER_LICENSE",
        held,
        record_id=held.driver_license_id,
        code=held.category_code,
        until=held.expiry_date,
        renewed=renewed,
    )


def _driver_qualification(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Même lignée que `workforce.expirations`, et une reconduction sans échéance solde aussi l'ancienne."""
    held, newer = DriverQualification, aliased(DriverQualification)
    renewed = exists().where(
        newer.tenant_id == held.tenant_id,
        newer.driver_id == held.driver_id,
        newer.qualification_type == held.qualification_type,
        newer.vehicle_category_id.is_not_distinct_from(held.vehicle_category_id),
        newer.site_id.is_not_distinct_from(held.site_id),
        newer.status == "VALID",
        or_(newer.valid_to.is_(None), newer.valid_to > held.valid_to),
    )
    return _expired_for_driver(
        auth,
        scope,
        "DRIVER_QUALIFICATION",
        held,
        record_id=held.driver_qualification_id,
        code=held.qualification_type,
        until=held.valid_to,
        renewed=renewed,
    )


def _hse_inspection(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Inspections en échec critique restées sans suite enregistrée.

    Suite : une action corrective non annulée (son retard est suivi par HSE_ACTION), ou une inspection
    ultérieure conforme du même engin avec la même checklist, quelle que soit sa version."""
    failed, later, action = HseInspection, aliased(HseInspection), HseCorrectiveAction
    used, again = aliased(HseChecklistTemplate), aliased(HseChecklistTemplate)
    followed = exists().where(
        action.tenant_id == failed.tenant_id,
        action.hse_inspection_id == failed.hse_inspection_id,
        action.status != "CANCELLED",
    )
    passed_since = (
        select(later.hse_inspection_id)
        .join(
            again,
            and_(
                again.tenant_id == later.tenant_id,
                again.hse_checklist_template_id == later.hse_checklist_template_id,
            ),
        )
        .where(
            later.tenant_id == failed.tenant_id,
            later.vehicle_id == failed.vehicle_id,
            later.result == "PASS",
            later.performed_at > failed.performed_at,
            again.code == used.code,
        )
        .correlate(failed, used)
        .exists()
    )
    return (
        _signal(
            "HSE_INSPECTION",
            signal_id=failed.hse_inspection_id,
            code="INSPECTION_FAILED",
            reference="INS-" + _padded(failed.number),
            state="NEW",
            source_state="FAIL",
            site_id=failed.site_id,
            vehicle_id=failed.vehicle_id,
            responsible_status="UNASSIGNED",
            occurred_at=failed.performed_at,
        )
        .select_from(failed)
        .join(
            used,
            and_(
                used.tenant_id == failed.tenant_id,
                used.hse_checklist_template_id == failed.hse_checklist_template_id,
            ),
        )
        .where(
            failed.tenant_id == auth.tenant_id,
            within(scope, failed.site_id),
            failed.result == "FAIL",
            ~followed,
            ~passed_since,
        )
    )


def _gps_quarantine(auth: Authorized, scope: PermissionScope) -> Select[Any]:
    """Un signal par traceur : une horloge fausse produit un point refusé à chaque émission.

    Site ACTUEL de l'engin, comme l'écran de traitement (`gps_future_quarantine`)."""
    point = FleetGpsQuarantinedPosition
    return (
        _signal(
            "GPS_QUARANTINE",
            signal_id=_text(point.vehicle_id) + ":" + point.device_id,
            code=func.min(point.reason),
            reference=point.device_id,
            state="NEW",
            source_state="PENDING",
            site_id=Vehicle.site_id,
            vehicle_id=point.vehicle_id,
            occurred_at=func.max(point.received_at),
            target=point.vehicle_id,
        )
        .join(Vehicle, and_(Vehicle.tenant_id == point.tenant_id, Vehicle.vehicle_id == point.vehicle_id))
        .where(point.tenant_id == auth.tenant_id, within(scope, Vehicle.site_id), point.status == "PENDING")
        .group_by(Vehicle.site_id, point.vehicle_id, point.device_id)
    )


def _gps_fed(auth: Authorized, sites: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    # Les positions sont purgées par la rétention : une alerte conservée prouve aussi une réception.
    return or_(
        exists().where(FleetGpsPosition.tenant_id == auth.tenant_id, sites(FleetGpsPosition.site_id)),
        exists().where(GpsAlert.tenant_id == auth.tenant_id, sites(GpsAlert.site_id)),
    )


def _gps_quarantine_fed(auth: Authorized, sites: Callable[[Any], ColumnElement[bool]]) -> ColumnElement[bool]:
    point = FleetGpsQuarantinedPosition
    return or_(_gps_fed(auth, sites), exists().where(point.tenant_id == auth.tenant_id, sites(point.site_id)))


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
    link: str  # {id} : enregistrement à ouvrir (colonne « target »)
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
    SourceSpec(
        "MAINTENANCE_DUE",
        "MAINTENANCE",
        "DEADLINE",
        "maintenance.preventive.read",
        "/maintenance",
        _maintenance_due,
    ),
    SourceSpec(
        "TYRE_ALERT",
        "MAINTENANCE",
        "STATISTICAL_OBSERVATION",
        "maintenance.tyre.read",
        "/pneus/{id}",
        _tyre,
    ),
    SourceSpec(
        "VEHICLE_DOCUMENT", "DOCUMENT", "DEADLINE", "fleet.document.read", "/vehicules/{id}", _document
    ),
    SourceSpec("HSE_ACTION", "HSE", "DEADLINE", "hse.incident.read", "/hse/{id}", _hse_action),
    SourceSpec(
        "GPS_QUARANTINE",
        "GEOLOCATION",
        "TECHNICAL_ANOMALY",
        "fleet.gps.manage",
        "/vehicules/{id}",
        _gps_quarantine,
        _gps_quarantine_fed,
    ),
    SourceSpec(
        "DRIVER_LICENSE",
        "DRIVER",
        "DEADLINE",
        "workforce.driver_license.read",
        "/conducteurs/{id}",
        _driver_license,
    ),
    SourceSpec(
        "DRIVER_QUALIFICATION",
        "DRIVER",
        "DEADLINE",
        "workforce.driver_qualification.read",
        "/conducteurs/{id}",
        _driver_qualification,
    ),
    SourceSpec(
        "HSE_INSPECTION",
        "HSE",
        "DECLARED_STATUS",
        "hse.inspection.read",
        "/hse/inspections/{id}",
        _hse_inspection,
    ),
    # Constat calculé par une règle déterministe sur les données (P9-08), pris en charge dans l'écran qualité.
    SourceSpec(
        "DATA_QUALITY_ANOMALY",
        "DATA_QUALITY",
        "STATISTICAL_OBSERVATION",
        "supervision.quality.read",
        "/qualite-donnees",
        _data_quality,
    ),
)
BY_SOURCE: dict[str, SourceSpec] = {spec.source: spec for spec in SOURCES}


def readable_scope(auth: Authorized, source: SignalSource) -> PermissionScope | None:
    return evaluate(auth.principal, BY_SOURCE[source].permission)
