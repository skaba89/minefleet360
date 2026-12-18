"""Tour de contrôle (P03-A) : agrégation en lecture seule, droits par source, isolation site et société.

Les signaux naissent par les API des modules ; seuls l'alerte GPS, la mesure de roue, l'association
capteur-engin, le point GPS refusé, l'échéance préventive, le pneu, le document, le conducteur et ses titres,
l'inspection et l'action HSE en retard sont insérés directement. PostgreSQL réel, RLS active.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import count, product
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.authz.matrix import load_matrix
from app.cli import change_iot_entitlement
from app.control_tower.sources import SOURCES
from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.fleet.gps_alert_models import GpsAlert
from app.fleet.gps_models import FleetGpsPosition, FleetGpsQuarantinedPosition
from app.fleet.models import VehicleDocument
from app.hse.models import HseChecklistTemplate, HseCorrectiveAction, HseInspection
from app.iot.models import IoTWheelMeasurement
from app.iot.review_storage import persist_review_events
from app.iot.wheel_review_rules import ReviewLimits
from app.maintenance.preventive_models import MaintenanceDue, MaintenancePlan
from app.maintenance.tyre_models import Tyre
from app.maintenance.tyre_service import alerts_for
from app.organization.models import Site
from app.workforce.models import Driver, DriverLicense, DriverQualification
from tests.conftest import API, Account, Api, TenantFixture

URL = f"{API}/control-tower/signals"
SITES_URL = f"{API}/control-tower/sites"
ALL = {spec.source for spec in SOURCES}
NOW = datetime.now(UTC).replace(microsecond=0)
Signals = dict[str, str]  # source -> signal_id


@dataclass
class Tower:
    a: TenantFixture
    b: TenantFixture
    ops: Account
    s1: Signals
    s2: Signals
    foreign: Signals
    vehicles: dict[str, str]  # site -> engin porteur des signaux


def _ok(resp, code: int = 201) -> dict:  # type: ignore[no-untyped-def,type-arg]
    assert resp.status_code == code, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _vehicle(client: TestClient, t: TenantFixture, site: str) -> str:
    headers = t.admin.headers
    category = client.get(f"{API}/vehicle-categories", headers=headers).json()[0]["vehicle_category_id"]
    body = {
        "site_id": str(t.sites[site]),
        "vehicle_category_id": category,
        "fleet_number": f"{site}-{uuid.uuid4().hex[:6]}",
    }
    return str(_ok(client.post(f"{API}/vehicles", headers=headers, json=body))["vehicle_id"])


def _bind(tenant: uuid.UUID, site: uuid.UUID, sensor: uuid.UUID, vehicle: str) -> None:
    """Association capteur-engin : lecture seule pour l'application, écrite ici par le propriétaire."""
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant)})
            conn.execute(
                text(
                    "CREATE POLICY test_tower_owner ON iot_wheel_binding TO mf_owner "
                    "USING (true) WITH CHECK (true)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO iot_wheel_binding "
                    "(tenant_id, site_id, sensor_id, vehicle_id, position_code, valid_from) "
                    "VALUES (:t, :site, :sensor, :vehicle, 'FL', :start)"
                ),
                {
                    "t": tenant,
                    "site": site,
                    "sensor": sensor,
                    "vehicle": vehicle,
                    "start": NOW - timedelta(5),
                },
            )
            conn.execute(text("DROP POLICY test_tower_owner ON iot_wheel_binding"))
    finally:
        engine.dispose()


def _wheel(client: TestClient, t: TenantFixture, site: str, vehicle: str) -> str:
    admin = t.admin.headers
    maker = _ok(
        client.post(f"{API}/iot/manufacturers", headers=admin, json={"name": f"OEM {uuid.uuid4().hex[:6]}"})
    )["manufacturer_id"]
    common = {"manufacturer_id": maker, "model": "Fictif"}
    gateway = _ok(
        client.post(
            f"{API}/iot/gateways",
            headers=admin,
            json={
                **common,
                "site_id": str(t.sites[site]),
                "external_id": f"G-{site}",
                "source_kind": "PHYSICAL",
            },
        )
    )["gateway_id"]
    sensor = uuid.UUID(
        _ok(
            client.post(
                f"{API}/iot/sensors",
                headers=admin,
                json={**common, "gateway_id": gateway, "external_id": f"C-{site}", "sensor_kind": "TPMS"},
            )
        )["sensor_id"]
    )
    _bind(t.tenant_id, t.sites[site], sensor, vehicle)
    measured = NOW - timedelta(hours=2)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        measurement = IoTWheelMeasurement(
            tenant_id=t.tenant_id,
            site_id=t.sites[site],
            sensor_id=sensor,
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            external_event_id=uuid.uuid4().hex,
            digest="c" * 64,
            measured_at=measured,
            received_at=measured,
            pressure_kpa=500,
        )
        db.add(measurement)
        db.flush()
        codes = persist_review_events(
            db,
            tenant_id=t.tenant_id,
            site_id=t.sites[site],
            measurement_id=measurement.measurement_id,
            limits=ReviewLimits(600, 1000, 100),
            evaluated_at=measured,
            maximum_age=timedelta(minutes=5),
            future_tolerance=timedelta(seconds=5),
        )
        assert codes == ("LOW_PRESSURE",)
        signal = f"{measurement.measurement_id}:LOW_PRESSURE"
        db.commit()
    return signal


def _gps(t: TenantFixture, site: str, vehicle: str, **extra: object) -> str:
    opened = NOW - timedelta(hours=1)
    values: dict[str, object] = {
        "kind": "OVERSPEED",
        "opened_at": opened,
        "last_measured_at": opened,
        "latitude": 10.0,
        "longitude": -12.0,
        "speed_limit_kmh": 50,
        "peak_speed_kmh": 72.0,
        **extra,
    }
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        alert = GpsAlert(
            tenant_id=t.tenant_id, site_id=t.sites[site], vehicle_id=uuid.UUID(vehicle), **values
        )
        db.add(alert)
        db.flush()
        alert_id = str(alert.gps_alert_id)
        db.commit()
    return alert_id


def _insert(t: TenantFixture, *rows: Any) -> None:
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for row in rows:
            row.tenant_id = t.tenant_id
            db.add(row)
            db.flush()
        db.commit()


def _dq_anomaly(t: TenantFixture, site: str, actor: Account, vehicle: str) -> str:
    """Anomalie de qualité suivie (P9-08), ouverte comme le ferait un passage : un seul signal par site."""
    anomaly_id = uuid.uuid4()
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.execute(
            text(
                "INSERT INTO data_quality_anomaly (data_quality_anomaly_id, tenant_id, site_id, check_code, "
                "check_version, domain, data_source, entity_id, reference, parameters, period_start, "
                "period_end, "
                "detected_at, detected_by) VALUES (:id, :t, :s, 'VEHICLE_WITHOUT_RATED_PAYLOAD', 1, 'FLEET', "
                "'vehicle', :v, :ref, '{}', :start, :now, :now, :actor)"
            ),
            {
                "id": anomaly_id,
                "t": t.tenant_id,
                "s": t.sites[site],
                "v": vehicle,
                "ref": f"QUALITE-{site}",
                "start": NOW - timedelta(days=30),
                "now": NOW - timedelta(minutes=1),
                "actor": actor.user_id,
            },
        )
        db.execute(
            text(
                "INSERT INTO data_quality_anomaly_event (tenant_id, data_quality_anomaly_id, seq, "
                "event_type, "
                "status, actor_user_id, occurred_at) VALUES (:t, :id, 1, 'DETECTED', 'OPEN', :actor, :now)"
            ),
            {"t": t.tenant_id, "id": anomaly_id, "actor": actor.user_id, "now": NOW - timedelta(minutes=1)},
        )
        db.commit()
    return str(anomaly_id)


def _due(t: TenantFixture, vehicle: str, **extra: Any) -> str:
    plan = MaintenancePlan(
        maintenance_plan_id=uuid.uuid4(),
        vehicle_id=uuid.UUID(vehicle),
        code=f"PM-{uuid.uuid4().hex[:6].upper()}",
        days_interval=30,
    )
    due = MaintenanceDue(
        maintenance_due_id=uuid.uuid4(),
        maintenance_plan_id=plan.maintenance_plan_id,
        vehicle_id=plan.vehicle_id,
        trigger_key=uuid.uuid4().hex,
        created_at=NOW - timedelta(hours=5),
        **{"trigger_kind": "DAYS", "due_on": NOW.date(), **extra},
    )
    _insert(t, plan, due)
    return str(due.maintenance_due_id)


def _tyre_row(t: TenantFixture, site: str, **extra: Any) -> Tyre:
    values: dict[str, Any] = {
        "tyre_id": uuid.uuid4(),
        "site_id": t.sites[site],
        "serial_number": f"SN-{uuid.uuid4().hex[:8].upper()}",
        "brand": "Fictif",
        "model": "Test",
        "size": "27.00R49",
        "category": "ALL_POSITION",
        "initial_tread_mm": 80,
        "scrap_tread_mm": 10,
        **extra,
    }
    return Tyre(**values)


def _document(vehicle: str, valid_until: date | None, **extra: Any) -> VehicleDocument:
    return VehicleDocument(
        vehicle_document_id=uuid.uuid4(),
        vehicle_id=uuid.UUID(vehicle),
        reference=f"POL-{uuid.uuid4().hex[:6].upper()}",
        valid_until=valid_until,
        **{"doc_type": "INSURANCE", **extra},
    )


def _action(t: TenantFixture, site: str, owner: Account, due: date, **extra: Any) -> HseCorrectiveAction:
    return HseCorrectiveAction(
        hse_corrective_action_id=uuid.uuid4(),
        site_id=t.sites[site],
        title="Action fictive",
        owner_user_id=owner.user_id,
        due_date=due,
        **extra,
    )


def _driver(t: TenantFixture, site: str, **extra: Any) -> Driver:
    return Driver(
        driver_id=uuid.uuid4(),
        site_id=t.sites[site],
        employee_number=f"MAT-{uuid.uuid4().hex[:6].upper()}",
        last_name="Nom-Secret",
        first_name="Fictif",
        **extra,
    )


def _license(driver: Driver, until: date, **extra: Any) -> DriverLicense:
    return DriverLicense(
        driver_license_id=uuid.uuid4(),
        driver_id=driver.driver_id,
        license_number=f"SECRET-{uuid.uuid4().hex[:8]}",
        issue_date=date(2020, 1, 1),
        expiry_date=until,
        **{"category_code": "C", **extra},
    )


def _qualification(driver: Driver, until: date | None, **extra: Any) -> DriverQualification:
    return DriverQualification(
        driver_qualification_id=uuid.uuid4(),
        driver_id=driver.driver_id,
        valid_to=until,
        **{"qualification_type": "SAFETY_TRAINING", "valid_from": date(2020, 1, 1), **extra},
    )


def _checklist(author: Account, code: str, version: int = 1) -> HseChecklistTemplate:
    return HseChecklistTemplate(
        hse_checklist_template_id=uuid.uuid4(),
        code=code,
        version=version,
        name=f"Checklist {code}",
        target_type="VEHICLE",
        items=[{"key": "freins", "label": "Freins", "critical": True}],
        active=version == 1,
        created_by=author.user_id,
    )


_numbers = count(900_001)


def _inspection(
    t: TenantFixture, site: str, template: HseChecklistTemplate, by: Account, **extra: Any
) -> HseInspection:
    values: dict[str, Any] = {
        "result": "FAIL",
        "performed_at": NOW - timedelta(minutes=40),
        "target_type": "VEHICLE",
        **extra,
    }
    failed = int(values["result"] == "FAIL")
    return HseInspection(
        hse_inspection_id=uuid.uuid4(),
        site_id=t.sites[site],
        number=next(_numbers),
        hse_checklist_template_id=template.hse_checklist_template_id,
        recorded_at=NOW,
        performed_by=by.user_id,
        nonconformities=failed,
        critical_nonconformities=failed,
        **values,
    )


def _refused_point(t: TenantFixture, site: str, vehicle: str, device: str, minutes: int) -> Any:
    received = NOW - timedelta(minutes=minutes)
    return FleetGpsQuarantinedPosition(
        vehicle_id=uuid.UUID(vehicle),
        site_id=t.sites[site],
        device_id=device,
        latitude=10.0,
        longitude=-12.0,
        recorded_at=received + timedelta(days=1),
        received_at=received,
    )


def _immobilize(client: TestClient, t: TenantFixture, vehicle: str, headers: dict[str, str]) -> None:
    url = f"{API}/vehicles/{vehicle}"
    version = client.get(url, headers=headers).headers["ETag"]
    _ok(
        client.post(
            f"{url}/status",
            headers={**headers, "If-Match": version},
            json={"status": "IMMOBILIZED", "reason_code": "SAFETY_BAN"},
        ),
        200,
    )


def _signals(client: TestClient, t: TenantFixture, ops: Account, site: str) -> tuple[Signals, str]:
    """Un signal ouvert par source sur ce site."""
    admin, site_id = t.admin.headers, str(t.sites[site])
    vehicle = _vehicle(client, t, site)
    wheel = _wheel(client, t, site, vehicle)
    tank = _ok(
        client.post(
            f"{API}/fuel/tanks",
            headers=admin,
            json={
                "site_id": site_id,
                "code": f"CUVE-{site}",
                "fuel_type": "DIESEL",
                "capacity_liters": 10000,
                "low_stock_threshold_liters": 500,
            },
        )
    )["fuel_tank_id"]
    # La cuve vide ouvre l'alerte de seuil au premier mouvement sous le seuil.
    _ok(
        client.post(
            f"{API}/fuel/tanks/{tank}/receipts",
            headers=admin,
            json={
                "liters": 100,
                "reference": f"BL-{site}",
                "occurred_at": (NOW - timedelta(hours=3)).isoformat(),
            },
        )
    )
    stock = client.get(f"{API}/fuel/alerts", headers=admin, params={"site_id": site_id}).json()["items"]
    assert len(stock) == 1
    pump = _ok(
        client.post(
            f"{API}/fuel/pumps",
            headers=admin,
            json={"fuel_tank_id": tank, "code": f"POMPE-{site}", "name": "Pompe fictive"},
        )
    )["fuel_pump_id"]
    readings = [
        _ok(
            client.post(
                f"{API}/fuel/pumps/{pump}/meter-readings",
                headers=admin,
                json={
                    "cumulative_liters": liters,
                    "measured_at": (NOW - timedelta(minutes=minutes)).isoformat(),
                    "source": "MANUAL",
                    "source_reference": f"REL-{liters}",
                },
            )
        )["fuel_pump_meter_reading_id"]
        for liters, minutes in ((100, 20), (160, 10))
    ]
    anomaly = _ok(
        client.post(
            f"{API}/fuel/pumps/{pump}/anomaly-cases",
            headers=admin,
            json={"start_reading_id": readings[0], "end_reading_id": readings[1]},
        )
    )["fuel_pump_anomaly_case_id"]
    order = _ok(
        client.post(
            f"{API}/work-orders",
            headers=ops.headers,
            json={"vehicle_id": vehicle, "symptom_code": "BRAKES", "priority": "HIGH"},
        )
    )["work_order_id"]
    stopped = _vehicle(client, t, site)
    _immobilize(client, t, stopped, ops.headers)
    incident = _ok(
        client.post(
            f"{API}/hse/incidents",
            headers=ops.headers,
            json={
                "site_id": site_id,
                "category": "NEAR_MISS",
                "severity": "MEDIUM",
                "title": "Événement fictif",
                "description": "Description fictive de l'événement observé.",
                "occurred_at": (NOW - timedelta(hours=4)).isoformat(),
            },
        )
    )["hse_incident_id"]
    tyre = _tyre_row(t, site, vehicle_id=uuid.UUID(vehicle), status="MOUNTED", position_code="FL")
    tyre.mounted_at, tyre.last_tread_mm = NOW, 9
    document = _document(vehicle, NOW.date() - timedelta(days=10))
    action = _action(t, site, ops, NOW.date() - timedelta(days=5), hse_incident_id=uuid.UUID(incident))
    _insert(t, tyre, document, action, _refused_point(t, site, vehicle, f"TRACEUR-{site}", 10))
    driver = _driver(t, site)
    expired = NOW.date() - timedelta(days=10)
    driving, training = _license(driver, expired), _qualification(driver, expired)
    template = _checklist(ops, f"TOUR-{site}")
    inspection = _inspection(t, site, template, ops, vehicle_id=uuid.UUID(vehicle))
    _insert(t, driver, driving, training, template, inspection)
    signals = {
        "DRIVER_LICENSE": str(driving.driver_license_id),
        "DRIVER_QUALIFICATION": str(training.driver_qualification_id),
        "HSE_INSPECTION": str(inspection.hse_inspection_id),
        "MAINTENANCE_DUE": _due(t, vehicle),
        "TYRE_ALERT": f"{tyre.tyre_id}:TREAD_AT_LIMIT",
        "VEHICLE_DOCUMENT": str(document.vehicle_document_id),
        "HSE_ACTION": str(action.hse_corrective_action_id),
        "GPS_QUARANTINE": f"{vehicle}:TRACEUR-{site}",
        "GPS_ALERT": _gps(t, site, vehicle),
        "WHEEL_REVIEW": wheel,
        "FUEL_PUMP_ANOMALY": anomaly,
        "FUEL_STOCK_ALERT": stock[0]["fuel_stock_alert_id"],
        "WORK_ORDER": order,
        "VEHICLE_IMMOBILIZED": stopped,
        "HSE_INCIDENT": incident,
        "DATA_QUALITY_ANOMALY": _dq_anomaly(t, site, ops, vehicle),
    }
    return signals, vehicle


@pytest.fixture(scope="module")
def tower(client: TestClient, api: Api) -> Tower:
    a, b = api.tenant(), api.tenant()
    for t in (a, b):
        assert change_iot_entitlement(t.tenant_id, True, "Tour de contrôle", True) == 0
    ops, ops_b = api.user(a, "OPS_MANAGER"), api.user(b, "OPS_MANAGER")
    s1, v1 = _signals(client, a, ops, "S1")
    s2, v2 = _signals(client, a, ops, "S2")
    foreign, _ = _signals(client, b, ops_b, "S1")
    return Tower(a, b, ops, s1, s2, foreign, {"S1": v1, "S2": v2})


def _get(client: TestClient, headers: dict[str, str], **params: object) -> dict:  # type: ignore[type-arg]
    return _ok(client.get(URL, headers=headers, params={"page_size": 100, **params}), 200)


def _ids(page: dict) -> set[tuple[str, str]]:  # type: ignore[type-arg]
    return {(i["source"], i["signal_id"]) for i in page["items"]}


def _status(page: dict) -> dict[str, str]:  # type: ignore[type-arg]
    return {s["source"]: s["status"] for s in page["sources"]}


def _item(page: dict, source: str, signal_id: str) -> dict:  # type: ignore[type-arg]
    return next(i for i in page["items"] if (i["source"], i["signal_id"]) == (source, signal_id))


def test_permission_grants_are_exactly_the_union_of_source_readers() -> None:
    """Ni élargissement (rôle sans aucune source), ni oubli (rôle lecteur d'une source refusé)."""
    matrix = load_matrix().permissions
    union: dict[str, set[str]] = {}
    for spec in SOURCES:
        assert matrix[spec.permission].site_bound
        for role, scopes in matrix[spec.permission].grants.items():
            union.setdefault(role, set()).update(scopes)
    granted = {role: set(scopes) for role, scopes in matrix["supervision.signal.read"].grants.items()}
    assert granted == union


def test_tenant_reader_sees_every_source_of_its_company_only(client: TestClient, tower: Tower) -> None:
    page = _get(client, tower.ops.headers)
    assert _ids(page) == set(tower.s1.items()) | set(tower.s2.items())
    assert page["total"] == 2 * len(ALL)
    assert set(_status(page).values()) == {"AVAILABLE"} and set(_status(page)) == ALL
    assert not any(signal in str(page) for signal in tower.foreign.values())


def test_signal_fields_keep_origin_values(client: TestClient, tower: Tower) -> None:
    page = _get(client, tower.ops.headers, site_id=str(tower.a.sites["S1"]))
    assert _ids(page) == set(tower.s1.items())
    gps = _item(page, "GPS_ALERT", tower.s1["GPS_ALERT"])
    assert (gps["nature"], gps["severity"], gps["state"], gps["source_state"], gps["provenance"]) == (
        "TECHNICAL_ANOMALY",
        None,
        "NEW",
        "ONGOING",
        None,
    )
    assert gps["vehicle_id"] == tower.vehicles["S1"] and gps["vehicle_fleet_number"].startswith("S1-")
    assert gps["responsible"] == {"status": "UNASSIGNED", "user_id": None, "display_name": None}
    wheel = _item(page, "WHEEL_REVIEW", tower.s1["WHEEL_REVIEW"])
    assert (wheel["code"], wheel["severity"], wheel["provenance"], wheel["source_state"]) == (
        "LOW_PRESSURE",
        None,
        "PHYSICAL",
        "UNREVIEWED",
    )
    assert wheel["reference"] == "C-S1"
    assert wheel["vehicle_id"] == tower.vehicles["S1"]  # association valable à l'instant de la mesure
    fuel = _item(page, "FUEL_PUMP_ANOMALY", tower.s1["FUEL_PUMP_ANOMALY"])
    assert (fuel["nature"], fuel["reference"], fuel["vehicle_id"]) == (
        "STATISTICAL_OBSERVATION",
        "POMPE-S1",
        None,
    )
    order = _item(page, "WORK_ORDER", tower.s1["WORK_ORDER"])
    shown = client.get(f"{API}/work-orders/{tower.s1['WORK_ORDER']}", headers=tower.ops.headers).json()
    assert (order["nature"], order["severity"], order["reference"], order["link"]) == (
        "DECLARED_INCIDENT",
        "HIGH",
        shown["reference"],
        f"/atelier/{tower.s1['WORK_ORDER']}",
    )
    stopped = _item(page, "VEHICLE_IMMOBILIZED", tower.s1["VEHICLE_IMMOBILIZED"])
    assert (stopped["state"], stopped["nature"], stopped["code"], stopped["immobilizing"]) == (
        "UNTRACKED",
        "DECLARED_STATUS",
        "SAFETY_BAN",
        True,
    )
    hse = _item(page, "HSE_INCIDENT", tower.s1["HSE_INCIDENT"])
    hse_shown = client.get(
        f"{API}/hse/incidents/{tower.s1['HSE_INCIDENT']}", headers=tower.ops.headers
    ).json()
    assert (hse["severity"], hse["reference"]) == ("MEDIUM", hse_shown["reference"])


WORKSHOP = {"WHEEL_REVIEW", "WORK_ORDER", "MAINTENANCE_DUE", "TYRE_ALERT"}

# Sources lisibles par rôle (attendu écrit à la main : il contrôle la matrice, sans la recopier).
ROLE_SOURCES = {
    ("TENANT_ADMIN", "TENANT"): {
        "WHEEL_REVIEW",
        "FUEL_PUMP_ANOMALY",
        "FUEL_STOCK_ALERT",
        "VEHICLE_IMMOBILIZED",
        "VEHICLE_DOCUMENT",
        "GPS_QUARANTINE",
        # P9-08 : anomalie suivie d'un contrôle de flotte (fleet.vehicle.read).
        "DATA_QUALITY_ANOMALY",
    },
    ("DIRECTION", "TENANT"): ALL - {"GPS_QUARANTINE", "DRIVER_LICENSE"},
    ("AUDITOR", "TENANT"): ALL - {"GPS_QUARANTINE"},
    ("OPS_MANAGER", "SITE"): ALL,
    # Ressources humaines : les titres des conducteurs, rien d'autre.
    ("HR", "TENANT"): {"DRIVER_LICENSE", "DRIVER_QUALIFICATION"},
    ("HR", "SITE"): {"DRIVER_LICENSE", "DRIVER_QUALIFICATION"},
    ("DISPATCHER", "SITE"): {
        "DRIVER_LICENSE",
        "DRIVER_QUALIFICATION",
        "HSE_INSPECTION",
        "GPS_ALERT",
        "WORK_ORDER",
        "VEHICLE_IMMOBILIZED",
        "HSE_INCIDENT",
        "MAINTENANCE_DUE",
        "VEHICLE_DOCUMENT",
        "HSE_ACTION",
    },
    ("WORKSHOP_CHIEF", "SITE"): {
        "DRIVER_QUALIFICATION",
        "HSE_INSPECTION",
        "WHEEL_REVIEW",
        "WORK_ORDER",
        "VEHICLE_IMMOBILIZED",
        "HSE_INCIDENT",
        "MAINTENANCE_DUE",
        "TYRE_ALERT",
        "VEHICLE_DOCUMENT",
        "HSE_ACTION",
    },
    ("MECHANIC", "SITE"): {
        "WHEEL_REVIEW",
        "WORK_ORDER",
        "VEHICLE_IMMOBILIZED",
        "MAINTENANCE_DUE",
        "TYRE_ALERT",
        "VEHICLE_DOCUMENT",
    },
    ("MECHANIC", "TENANT"): {"WHEEL_REVIEW", "VEHICLE_IMMOBILIZED", "TYRE_ALERT", "VEHICLE_DOCUMENT"},
    ("STOREKEEPER", "SITE"): {"VEHICLE_IMMOBILIZED", "TYRE_ALERT", "VEHICLE_DOCUMENT"},
    ("STOREKEEPER", "TENANT"): {"TYRE_ALERT"},
    ("FUEL_MANAGER", "SITE"): {
        "FUEL_PUMP_ANOMALY",
        "FUEL_STOCK_ALERT",
        "VEHICLE_IMMOBILIZED",
        "VEHICLE_DOCUMENT",
    },
    ("HSE", "SITE"): {
        "DRIVER_LICENSE",
        "DRIVER_QUALIFICATION",
        "HSE_INSPECTION",
        "GPS_ALERT",
        "WHEEL_REVIEW",
        "WORK_ORDER",
        "VEHICLE_IMMOBILIZED",
        "HSE_INCIDENT",
        "VEHICLE_DOCUMENT",
        "HSE_ACTION",
    },
    ("FINANCE", "SITE"): {"FUEL_STOCK_ALERT", "VEHICLE_IMMOBILIZED", "TYRE_ALERT", "VEHICLE_DOCUMENT"},
}


@pytest.mark.parametrize(("role", "scope"), sorted(ROLE_SOURCES))
def test_role_sees_only_its_sources_on_its_sites(
    client: TestClient, api: Api, tower: Tower, role: str, scope: str
) -> None:
    allowed = ROLE_SOURCES[(role, scope)]
    reader = api.user(tower.a, role, scope, "S1" if scope == "SITE" else None)
    page = _get(client, reader.headers)
    expected = {(s, i) for s, i in tower.s1.items() if s in allowed}
    if scope == "TENANT":
        expected |= {(s, i) for s, i in tower.s2.items() if s in allowed}
    assert _ids(page) == expected and page["total"] == len(expected)
    # Une source refusée est annoncée comme telle, jamais confondue avec « aucun signal ».
    assert _status(page) == {s: "AVAILABLE" if s in allowed else "NOT_AUTHORIZED" for s in ALL}


@pytest.mark.parametrize(("role", "scope"), [("DRIVER", "SITE"), ("FUEL_MANAGER", "TENANT")])
def test_role_without_any_source_is_refused(
    client: TestClient, api: Api, tower: Tower, role: str, scope: str
) -> None:
    reader = api.user(tower.a, role, scope, "S1" if scope == "SITE" else None)
    resp = client.get(URL, headers=reader.headers)
    assert (resp.status_code, resp.json()["code"]) == (403, "PERMISSION_DENIED")


def test_filters_never_reach_another_site_or_company(client: TestClient, api: Api, tower: Tower) -> None:
    local = api.user(tower.a, "OPS_MANAGER", "SITE", "S1").headers
    for site in (tower.a.sites["S2"], tower.b.sites["S1"], uuid.uuid4()):
        resp = client.get(URL, headers=local, params={"site_id": str(site)})
        assert (resp.status_code, resp.json()["code"]) == (404, "NOT_FOUND")
    # Portée société : le site d'une autre société reste introuvable.
    foreign = client.get(URL, headers=tower.ops.headers, params={"site_id": str(tower.b.sites["S1"])})
    assert foreign.status_code == 404
    assert _get(client, local, vehicle_id=tower.vehicles["S2"])["total"] == 0
    assert _get(client, local, fleet_number="S2-")["total"] == 0


def test_mixed_grants_are_partial_and_never_combine_sites(client: TestClient, api: Api, tower: Tower) -> None:
    """Carburant sur S1 et atelier sur S2 : aucune des deux permissions ne déborde sur l'autre site."""
    reader = api.user(tower.a, "FUEL_MANAGER", "SITE", "S1")
    body = {
        "user_account_id": str(reader.user_id),
        "role_code": "MECHANIC",
        "scope_type": "SITE",
        "site_id": str(tower.a.sites["S2"]),
    }
    _ok(client.post(f"{API}/role-assignments", headers=tower.a.admin.headers, json=body))
    page = _get(client, reader.headers)
    fuel, workshop = {"FUEL_PUMP_ANOMALY", "FUEL_STOCK_ALERT"}, WORKSHOP
    both = {"VEHICLE_IMMOBILIZED", "VEHICLE_DOCUMENT"}
    assert _ids(page) == {(s, tower.s1[s]) for s in fuel | both} | {(s, tower.s2[s]) for s in workshop | both}
    coverage = {s["source"]: (s["status"], s["covered_site_ids"]) for s in page["sources"]}
    for source in fuel:
        assert coverage[source] == ("PARTIAL", [str(tower.a.sites["S1"])])
    for source in workshop:
        assert coverage[source] == ("PARTIAL", [str(tower.a.sites["S2"])])
    assert coverage["VEHICLE_IMMOBILIZED"] == ("AVAILABLE", None)
    on_s2 = _get(client, reader.headers, site_id=str(tower.a.sites["S2"]))
    assert _status(on_s2)["FUEL_STOCK_ALERT"] == "NOT_AUTHORIZED"
    assert _status(on_s2)["WORK_ORDER"] == "AVAILABLE"


def test_filters_and_exact_totals(client: TestClient, tower: Tower) -> None:
    headers, site = tower.ops.headers, str(tower.a.sites["S1"])

    def sources(**params: object) -> set[str]:
        page = _get(client, headers, site_id=site, **params)
        assert page["total"] == len(page["items"])
        return {i["source"] for i in page["items"]}

    on_vehicle = WORKSHOP | {"GPS_ALERT", "VEHICLE_DOCUMENT", "GPS_QUARANTINE", "HSE_INSPECTION"}
    titles = {"DRIVER_LICENSE", "DRIVER_QUALIFICATION"}
    untracked = {"VEHICLE_IMMOBILIZED", "TYRE_ALERT", "VEHICLE_DOCUMENT", "HSE_ACTION"} | titles
    assert sources(vehicle_id=tower.vehicles["S1"]) == on_vehicle
    assert sources(category="FUEL") == {"FUEL_PUMP_ANOMALY", "FUEL_STOCK_ALERT"}
    assert sources(category="MAINTENANCE") == {
        "WORK_ORDER",
        "VEHICLE_IMMOBILIZED",
        "MAINTENANCE_DUE",
        "TYRE_ALERT",
    }
    assert sources(category="DOCUMENT") == {"VEHICLE_DOCUMENT"}
    assert sources(nature="DEADLINE") == {"MAINTENANCE_DUE", "VEHICLE_DOCUMENT", "HSE_ACTION"} | titles
    assert sources(category="DRIVER") == titles
    assert sources(nature="DECLARED_STATUS") == {"VEHICLE_IMMOBILIZED", "HSE_INSPECTION"}
    assert sources(nature="DECLARED_INCIDENT") == {"WORK_ORDER", "HSE_INCIDENT"}
    assert sources(severity="HIGH") == {"WORK_ORDER"}
    assert sources(severity="MEDIUM") == {"HSE_INCIDENT"}
    assert sources(severity="NONE") == ALL - {"WORK_ORDER", "HSE_INCIDENT"}
    assert sources(state="UNTRACKED") == untracked
    assert sources(state="NEW") == ALL - untracked
    assert sources(state="IN_PROGRESS") == set()
    assert sources(responsible_user_id=str(uuid.uuid4())) == set()
    window = {
        "occurred_from": (NOW - timedelta(hours=4)).isoformat(),
        "occurred_to": (NOW - timedelta(hours=1)).isoformat(),
    }
    assert sources(**window) == {"HSE_INCIDENT", "WHEEL_REVIEW"}  # borne de fin exclue : GPS à -1 h
    fleet = _get(client, headers, vehicle_id=tower.vehicles["S1"])["items"][0]["vehicle_fleet_number"]
    assert sources(fleet_number=fleet.lower()) == on_vehicle
    assert sources(fleet_number="%") == set()  # aucun caractère joker


@pytest.mark.parametrize(
    "params",
    [
        {"occurred_from": "2026-12-01T00:00:00"},
        {"occurred_from": "2026-12-02T00:00:00Z", "occurred_to": "2026-12-01T00:00:00Z"},
        {"severity": "CERTIFIED"},
        {"category": "AUTRE"},
        {"tenant_id": str(uuid.uuid4())},
        {"page_size": "100000"},
    ],
)
def test_invalid_queries_are_422(client: TestClient, tower: Tower, params: dict[str, str]) -> None:
    assert client.get(URL, headers=tower.ops.headers, params=params).status_code == 422


def test_pagination_is_stable_complete_and_totals_survive_empty_pages(
    client: TestClient, tower: Tower
) -> None:
    full = [(i["source"], i["signal_id"]) for i in _get(client, tower.ops.headers)["items"]]
    walked = []
    for number in range(1, -(-2 * len(ALL) // 3) + 1):
        page = _get(client, tower.ops.headers, page=number, page_size=3)
        assert page["total"] == 2 * len(ALL)
        walked += [(i["source"], i["signal_id"]) for i in page["items"]]
    assert walked == full and len(set(walked)) == 2 * len(ALL)
    beyond = _get(client, tower.ops.headers, page=2 * len(ALL), page_size=3)
    assert (beyond["items"], beyond["total"]) == ([], 2 * len(ALL))


def test_equal_timestamps_do_not_duplicate_or_skip(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    expected = {
        _gps(t, "S1", _vehicle(client, t, "S1"), opened_at=NOW, last_measured_at=NOW) for _ in range(7)
    }
    walked = [
        i["signal_id"]
        for number in range(1, 5)
        for i in _get(client, ops.headers, page=number, page_size=2)["items"]
    ]
    assert len(walked) == 7 and set(walked) == expected


def test_handled_signals_leave_the_list(client: TestClient, api: Api) -> None:
    """La tour suit les décisions prises dans les modules ; elle n'en prend aucune."""
    t = api.tenant()
    assert change_iot_entitlement(t.tenant_id, True, "Tour de contrôle", True) == 0
    ops, hse = api.user(t, "OPS_MANAGER"), api.user(t, "HSE")
    signals, vehicle = _signals(client, t, ops, "S1")

    before = _ids(_get(client, ops.headers, responsible_user_id=str(ops.user_id)))
    alert = signals["GPS_ALERT"]
    _ok(client.post(f"{API}/gps/alerts/{alert}/acknowledge", headers=ops.headers, json={}), 200)
    ended = _gps(t, "S1", vehicle, closed_at=NOW)

    def gps() -> list[dict]:  # type: ignore[type-arg]
        items = _get(client, ops.headers, category="GEOLOCATION")["items"]
        return [i for i in items if i["source"] == "GPS_ALERT"]

    # Prise en compte mais toujours en cours : encore ouverte. Terminée non prise en compte : à traiter.
    assert {(i["signal_id"], i["state"], i["source_state"]) for i in gps()} == {
        (alert, "IN_PROGRESS", "ACKNOWLEDGED"),
        (ended, "NEW", "ENDED"),
    }
    _ok(client.post(f"{API}/gps/alerts/{ended}/acknowledge", headers=ops.headers, json={}), 200)
    assert {i["signal_id"] for i in gps()} == {alert}
    stock = signals["FUEL_STOCK_ALERT"]
    _ok(client.post(f"{API}/fuel/alerts/{stock}/acknowledge", headers=ops.headers), 200)
    # Qui prend une alerte en compte en devient responsable ; les autres signaux ne lui sont pas attribués.
    taken = _get(client, ops.headers, responsible_user_id=str(ops.user_id))
    new = {("GPS_ALERT", alert), ("FUEL_STOCK_ALERT", stock)}
    assert _ids(taken) - before == new and not before & new
    person = {"status": "ASSIGNED", "user_id": str(ops.user_id), "display_name": None}
    assert all(i["responsible"] == person for i in taken["items"] if (i["source"], i["signal_id"]) in new)
    # La même personne est nommée sur une action HSE de cette page : son nom ne déborde pas sur les alertes.
    assert "Nom-Test OPS_MANAGER" in {i["responsible"]["display_name"] for i in taken["items"]}
    assert _get(client, hse.headers, responsible_user_id=str(hse.user_id))["total"] == 0

    measurement, code = signals["WHEEL_REVIEW"].split(":")

    def decide(who: Account, action: str, **extra: object) -> dict:  # type: ignore[type-arg]
        body = {"measurement_id": measurement, "review_code": code, "action": action, "note": "Test", **extra}
        return _ok(client.post(f"{API}/iot/review-decisions", headers=who.headers, json=body), 200)

    def wheel() -> tuple[str, str, str, str | None]:
        item = _get(client, ops.headers, category="WHEEL")["items"][0]
        return (
            item["state"],
            item["source_state"],
            item["responsible"]["status"],
            item["responsible"]["user_id"],
        )

    decide(ops, "QUALIFIED")
    assert wheel() == ("IN_PROGRESS", "QUALIFIED", "UNASSIGNED", None)
    first = decide(ops, "ASSIGNED", assignee_user_id=str(ops.user_id))
    decide(ops, "ACKNOWLEDGED")
    assert wheel() == ("IN_PROGRESS", "ACKNOWLEDGED", "ASSIGNED", str(ops.user_id))
    decide(
        ops,
        "REASSIGNED",
        assignee_user_id=str(hse.user_id),
        assignment_decision_id=first["decision_id"],
    )
    # L'ancienne prise en compte ne vaut pas pour le nouvel affectataire.
    assert wheel() == ("IN_PROGRESS", "ASSIGNED", "ASSIGNED", str(hse.user_id))
    mine = _get(client, hse.headers, responsible_user_id=str(hse.user_id))
    assert _ids(mine) == {("WHEEL_REVIEW", signals["WHEEL_REVIEW"])}
    decide(hse, "ACKNOWLEDGED")
    decide(ops, "RESOLVED", resolution_code="PRESSURE_CORRECTED")
    assert _get(client, ops.headers, category="WHEEL")["total"] == 0

    case = f"{API}/fuel/anomaly-cases/{signals['FUEL_PUMP_ANOMALY']}/events"
    states = []
    for who, event in ((ops, "ACKNOWLEDGED"), (ops, "JUSTIFIED"), (ops, "CLOSED")):
        body = {"event_type": event, "justification": "Justification fictive"}
        _ok(client.post(case, headers=who.headers, json=body))
        items = _get(client, ops.headers, nature="STATISTICAL_OBSERVATION")["items"]
        states.append([i["source_state"] for i in items if i["source"] == "FUEL_PUMP_ANOMALY"])
    assert states == [["ACKNOWLEDGED"], ["JUSTIFIED"], []]


def test_breakdown_immobilization_is_listed_once_and_mechanic_stays_masked(
    client: TestClient, api: Api
) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    vehicle = _vehicle(client, t, "S1")
    order = _ok(
        client.post(
            f"{API}/work-orders",
            headers=ops.headers,
            json={
                "vehicle_id": vehicle,
                "symptom_code": "ENGINE",
                "priority": "CRITICAL",
                "immobilize": True,
            },
        )
    )["work_order_id"]
    url = f"{API}/work-orders/{order}"
    mechanic = api.user(t, "MECHANIC", "SITE", "S1")
    for body in ({"action": "APPROVE"}, {"action": "ASSIGN", "assigned_to": str(mechanic.user_id)}):
        version = client.get(url, headers=ops.headers).headers["ETag"]
        _ok(client.post(f"{url}/decision", headers={**ops.headers, "If-Match": version}, json=body), 200)
    page = _get(client, ops.headers)
    assert _ids(page) == {("WORK_ORDER", order)} and page["items"][0]["immobilizing"] is True
    assert page["items"][0]["responsible"] == {
        "status": "ASSIGNED",
        "user_id": str(mechanic.user_id),
        "display_name": "Nom-Test MECHANIC",
    }
    assert _get(client, ops.headers, responsible_user_id=str(mechanic.user_id))["total"] == 1
    # Le magasinier ne voit pas l'OT : l'immobilisation lui est montrée par l'état de l'engin.
    keeper = _get(client, api.user(t, "STOREKEEPER", "SITE", "S1").headers)
    assert _ids(keeper) == {("VEHICLE_IMMOBILIZED", vehicle)}
    # Dispatcher et HSE : comme dans l'atelier, pas de nom — et le filtre ne le révèle pas.
    for role in ("DISPATCHER", "HSE"):
        reader = api.user(t, role, "SITE", "S1").headers
        shown = _get(client, reader)["items"][0]["responsible"]
        assert shown == {"status": "HIDDEN", "user_id": None, "display_name": None}
        assert _get(client, reader, responsible_user_id=str(mechanic.user_id))["total"] == 0


def test_automatic_sources_without_measurement_are_announced_as_no_data(client: TestClient, api: Api) -> None:
    t = api.tenant()
    page = _get(client, api.user(t, "OPS_MANAGER").headers)
    assert (page["items"], page["total"]) == ([], 0)
    status = _status(page)
    automatic = {"GPS_ALERT", "WHEEL_REVIEW", "GPS_QUARANTINE"}
    assert {s for s, v in status.items() if v == "NO_DATA"} == automatic
    assert {s for s, v in status.items() if v == "AVAILABLE"} == ALL - automatic


def test_route_is_read_only(client: TestClient, tower: Tower) -> None:
    operations = client.get(f"{API}/openapi.json").json()["paths"]
    assert [list(v) for k, v in operations.items() if "/control-tower" in k] == [["get"], ["get"]]


# --- P03-B : synthèse par site --------------------------------------------------------------------------


def _sites(client: TestClient, headers: dict[str, str], **params: object) -> dict[str, dict[str, dict]]:  # type: ignore[type-arg]
    """site_id -> source -> ligne de synthèse."""
    page = _ok(client.get(SITES_URL, headers=headers, params=params), 200)
    return {i["site_id"]: {s["source"]: s for s in i["sources"]} for i in page["items"]}


def test_site_overview_matches_the_signal_list(client: TestClient, tower: Tower) -> None:
    headers = tower.ops.headers
    overview = _sites(client, headers)
    assert str(tower.b.sites["S1"]) not in overview
    for site_id, sources in overview.items():
        page = _get(client, headers, site_id=site_id)
        assert set(sources) == ALL
        for source, row in sources.items():
            listed = [i for i in page["items"] if i["source"] == source]
            if row["status"] == "NO_DATA":
                assert listed == [] and row["open"] is None
                continue
            assert row["status"] == "AVAILABLE"
            assert row["open"] == len(listed)
            assert row["new"] == sum(i["state"] == "NEW" for i in listed)
            assert row["oldest_open_at"] == min((i["occurred_at"] for i in listed), default=None)
    assert all(row["open"] == 1 for row in overview[str(tower.a.sites["S1"])].values())


@pytest.mark.parametrize(("role", "scope"), sorted(ROLE_SOURCES))
def test_site_overview_respects_role_sources_and_sites(
    client: TestClient, api: Api, tower: Tower, role: str, scope: str
) -> None:
    allowed = ROLE_SOURCES[(role, scope)]
    reader = api.user(tower.a, role, scope, "S1" if scope == "SITE" else None)
    overview = _sites(client, reader.headers)
    s1, s2 = str(tower.a.sites["S1"]), str(tower.a.sites["S2"])
    assert s1 in overview and (s2 in overview) == (scope == "TENANT")
    if scope == "SITE":
        assert set(overview) == {s1}
    for source, row in overview[s1].items():
        if source in allowed:
            assert (row["status"], row["open"]) == ("AVAILABLE", 1)
        else:
            # Ni zéro trompeur, ni date qui révélerait l'activité d'un module interdit.
            assert row == {
                "source": source,
                "category": row["category"],
                "status": "NOT_AUTHORIZED",
                "open": None,
                "new": None,
                "critical": None,
                "oldest_open_at": None,
                "last_measured_at": None,
            }


def test_site_overview_never_combines_mixed_grants(client: TestClient, api: Api, tower: Tower) -> None:
    reader = api.user(tower.a, "FUEL_MANAGER", "SITE", "S1")
    body = {
        "user_account_id": str(reader.user_id),
        "role_code": "MECHANIC",
        "scope_type": "SITE",
        "site_id": str(tower.a.sites["S2"]),
    }
    _ok(client.post(f"{API}/role-assignments", headers=tower.a.admin.headers, json=body))
    overview = _sites(client, reader.headers)
    read = {
        site: {s for s, row in overview[str(tower.a.sites[site])].items() if row["status"] == "AVAILABLE"}
        for site in ("S1", "S2")
    }
    assert read == {
        "S1": {"FUEL_PUMP_ANOMALY", "FUEL_STOCK_ALERT", "VEHICLE_IMMOBILIZED", "VEHICLE_DOCUMENT"},
        "S2": WORKSHOP | {"VEHICLE_IMMOBILIZED", "VEHICLE_DOCUMENT"},
    }
    assert overview[str(tower.a.sites["S1"])]["WHEEL_REVIEW"]["last_measured_at"] is None


def test_site_overview_refuses_roles_without_source(client: TestClient, api: Api, tower: Tower) -> None:
    resp = client.get(SITES_URL, headers=api.user(tower.a, "DRIVER", "SITE", "S1").headers)
    assert (resp.status_code, resp.json()["code"]) == (403, "PERMISSION_DENIED")


def test_site_overview_freshness_and_silent_site(client: TestClient, api: Api) -> None:
    """La dernière mesure est celle du site ; un site muet le dit au lieu d'afficher zéro."""
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER").headers
    vehicle = _vehicle(client, t, "S1")
    silent = _sites(client, ops)[str(t.sites["S1"])]["GPS_ALERT"]
    assert (silent["status"], silent["open"], silent["last_measured_at"]) == ("NO_DATA", None, None)
    last = NOW - timedelta(hours=7)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for age in (timedelta(hours=9), timedelta(hours=7), timedelta(hours=8)):
            db.add(
                FleetGpsPosition(
                    tenant_id=t.tenant_id,
                    site_id=t.sites["S1"],
                    vehicle_id=uuid.UUID(vehicle),
                    device_id="FICTIF-1",
                    latitude=10.0,
                    longitude=-12.0,
                    recorded_at=NOW - age,
                )
            )
        db.commit()
    overview = _sites(client, ops)
    fed, other = (overview[str(t.sites[site])]["GPS_ALERT"] for site in ("S1", "S2"))
    assert (fed["status"], fed["open"]) == ("AVAILABLE", 0)
    assert datetime.fromisoformat(fed["last_measured_at"]) == last
    assert (other["status"], other["open"]) == ("NO_DATA", None)


def test_site_overview_counts_critical_only_where_the_source_rates(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER").headers
    for priority in ("CRITICAL", "HIGH"):
        body = {"vehicle_id": _vehicle(client, t, "S1"), "symptom_code": "BRAKES", "priority": priority}
        _ok(client.post(f"{API}/work-orders", headers=ops, json=body))
    sources = _sites(client, ops)[str(t.sites["S1"])]
    assert (sources["WORK_ORDER"]["open"], sources["WORK_ORDER"]["critical"]) == (2, 1)
    assert sources["HSE_INCIDENT"]["critical"] == 0
    assert sources["FUEL_STOCK_ALERT"]["critical"] is None


def test_site_overview_pagination_is_complete(client: TestClient, tower: Tower) -> None:
    whole = list(_sites(client, tower.ops.headers))
    paged: list[str] = []
    for number in range(1, len(whole) + 1):
        paged += _sites(client, tower.ops.headers, page=number, page_size=1)
    assert paged == whole
    assert _sites(client, tower.ops.headers, page=len(whole) + 1, page_size=1) == {}


# --- Échéances, pneus, documents, actions HSE et quarantaine GPS ------------------------------------------


def _of(client: TestClient, who: Account, source: str) -> dict[str, dict]:  # type: ignore[type-arg]
    return {i["signal_id"]: i for i in _get(client, who.headers)["items"] if i["source"] == source}


def test_deadline_signals_point_to_their_record(client: TestClient, tower: Tower) -> None:
    page = _get(client, tower.ops.headers, site_id=str(tower.a.sites["S1"]))
    vehicle = tower.vehicles["S1"]
    links = {
        source: _item(page, source, tower.s1[source])["link"]
        for source in ("MAINTENANCE_DUE", "TYRE_ALERT", "VEHICLE_DOCUMENT", "HSE_ACTION", "GPS_QUARANTINE")
    }
    assert links == {
        "MAINTENANCE_DUE": "/maintenance",
        "TYRE_ALERT": f"/pneus/{tower.s1['TYRE_ALERT'].split(':')[0]}",
        "VEHICLE_DOCUMENT": f"/vehicules/{vehicle}",
        "HSE_ACTION": f"/hse/{tower.s1['HSE_INCIDENT']}",
        "GPS_QUARANTINE": f"/vehicules/{vehicle}",
    }
    action = _item(page, "HSE_ACTION", tower.s1["HSE_ACTION"])
    incident = _item(page, "HSE_INCIDENT", tower.s1["HSE_INCIDENT"])
    assert action["reference"] == incident["reference"]
    assert action["responsible"] == {
        "status": "ASSIGNED",
        "user_id": str(tower.ops.user_id),
        "display_name": "Nom-Test OPS_MANAGER",
    }


def test_tyre_alerts_are_those_of_the_tyre_module(client: TestClient, api: Api) -> None:
    """Le calcul SQL et `alerts_for` donnent les mêmes alertes, bornes comprises."""
    t = api.tenant()
    vehicle = uuid.UUID(_vehicle(client, t, "S1"))
    tyres = []
    old, recent = NOW - timedelta(days=31), NOW - timedelta(days=29)
    treads = (None, Decimal("10"), Decimal("10.1"), Decimal("13"), Decimal("13.1"))
    pressures = ((None, 700), (700, None), (700, 630), (700, 629), (700, 770), (700, 771))
    for n, (tread, (nominal, pressure)) in enumerate(product(treads, pressures)):
        tyres.append(
            _tyre_row(t, "S1", last_tread_mm=tread, nominal_pressure_kpa=nominal, last_pressure_kpa=pressure)
        )
        mounted, inspected = ((old, None), (old, recent), (old, old), (recent, old), (recent, None))[n % 5]
        tyres.append(
            _tyre_row(
                t,
                "S1",
                status="MOUNTED",
                vehicle_id=vehicle,
                position_code=f"P{n}",
                mounted_at=mounted,
                last_inspected_at=inspected,
                last_tread_mm=tread,
            )
        )
    tyres.append(_tyre_row(t, "S1", status="SCRAPPED", last_tread_mm=1, scrap_reason="WORN_OUT"))
    expected = {f"{tyre.tyre_id}:{code}" for tyre in tyres for code in alerts_for(tyre, datetime.now(UTC))}
    _insert(t, *tyres)
    assert {e.split(":")[1] for e in expected} == {
        "TREAD_AT_LIMIT",
        "TREAD_LOW",
        "PRESSURE_DEVIATION",
        "INSPECTION_OVERDUE",
    }
    assert set(_of(client, api.user(t, "OPS_MANAGER"), "TYRE_ALERT")) == expected


def test_only_expired_documents_without_valid_successor(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    today = NOW.date()
    past, future = today - timedelta(days=3), today + timedelta(days=3)

    def vehicle(*documents: tuple[date | None, dict[str, Any]]) -> list[str]:
        owner = _vehicle(client, t, "S1")
        rows = [_document(owner, until, **extra) for until, extra in documents]
        _insert(t, *rows)
        return [str(row.vehicle_document_id) for row in rows]

    expired = vehicle((past, {}))
    vehicle((future, {}))  # encore valable : jamais un signal, même proche de l'échéance
    vehicle((past, {}), (future, {}))  # renouvelé
    other_type = vehicle((past, {}), (future, {"doc_type": "TECHNICAL_INSPECTION"}))
    not_started = vehicle((past, {}), (today + timedelta(days=90), {"valid_from": future}))
    vehicle((past, {"status": "WITHDRAWN", "status_reason": "ENTRY_ERROR"}))
    assert set(_of(client, ops, "VEHICLE_DOCUMENT")) == {expired[0], other_type[0], not_started[0]}


def test_expiry_follows_the_local_day_of_the_site(client: TestClient, api: Api) -> None:
    """Un même jour d'échéance est dépassé ou non selon le fuseau du site (UTC+14 contre UTC-11)."""
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.get_one(Site, t.sites["S1"]).timezone = "Pacific/Kiritimati"
        db.get_one(Site, t.sites["S2"]).timezone = "Pacific/Pago_Pago"
        db.commit()
    now = datetime.now(UTC)
    west = (now - timedelta(hours=11)).date()  # aujourd'hui à Pago Pago, déjà passé à Kiritimati
    documents = {site: _document(_vehicle(client, t, site), west) for site in ("S1", "S2")}
    incident = {
        site: uuid.UUID(
            _ok(
                client.post(
                    f"{API}/hse/incidents",
                    headers=ops.headers,
                    json={
                        "site_id": str(t.sites[site]),
                        "category": "NEAR_MISS",
                        "severity": "LOW",
                        "title": "Événement fictif",
                        "description": "Description fictive de l'événement observé.",
                        "occurred_at": NOW.isoformat(),
                    },
                )
            )["hse_incident_id"]
        )
        for site in ("S1", "S2")
    }
    actions = {site: _action(t, site, ops, west, hse_incident_id=incident[site]) for site in ("S1", "S2")}
    _insert(t, *documents.values(), *actions.values())
    shown = _of(client, ops, "VEHICLE_DOCUMENT")
    assert set(shown) == {str(documents["S1"].vehicle_document_id)}
    late = _of(client, ops, "HSE_ACTION")
    assert set(late) == {str(actions["S1"].hse_corrective_action_id)}
    # Minuit au site : 14 h d'avance sur UTC.
    midnight = datetime.combine(west + timedelta(days=1), datetime.min.time(), UTC) - timedelta(hours=14)
    for signal in (*shown.values(), *late.values()):
        assert datetime.fromisoformat(signal["occurred_at"]) == midnight
    listed = client.get(f"{API}/hse/corrective-actions", headers=ops.headers).json()["items"]
    assert {a["hse_corrective_action_id"] for a in listed if a["overdue"]} == set(late)


def test_driver_titles_follow_the_expirations_screen_without_personal_data(
    client: TestClient, api: Api
) -> None:
    t = api.tenant()
    hr = api.user(t, "HR")
    today = NOW.date()
    past, older, future = (today + timedelta(days=d) for d in (-3, -30, 3))

    def driver(*titles: Any, **extra: Any) -> tuple[Driver, list[str]]:
        who = _driver(t, "S1", **extra)
        rows = [build(who, until, **more) for build, until, more in titles]
        _insert(t, who, *rows)
        key = {DriverLicense: "driver_license_id", DriverQualification: "driver_qualification_id"}
        return who, [str(getattr(row, key[type(row)])) for row in rows]

    who, expired = driver((_license, past, {}), (_license, older, {}))
    driver((_license, future, {}))  # encore valable
    driver((_license, past, {}), (_license, future, {}))  # renouvelé
    _, other = driver((_license, past, {}), (_license, future, {"category_code": "D"}))
    driver((_license, past, {"status": "WITHDRAWN"}))
    driver((_license, past, {}), (_qualification, past, {}), status="INACTIVE", exit_date=past)
    _, lapsed = driver((_qualification, past, {}), (_qualification, future, {"qualification_type": "OTHER"}))
    driver(
        (_qualification, past, {}), (_qualification, None, {"valid_from": today})
    )  # reconduite sans échéance
    driver((_qualification, past, {}), (_qualification, future, {"valid_from": today}))

    licenses, trainings = (_of(client, hr, s) for s in ("DRIVER_LICENSE", "DRIVER_QUALIFICATION"))
    assert set(licenses) == {expired[0], other[0]}
    assert set(trainings) == {lapsed[0]}
    shown = licenses[expired[0]]
    assert (shown["reference"], shown["code"], shown["link"], shown["overdue"]) == (
        who.employee_number,
        "C",
        f"/conducteurs/{who.driver_id}",
        True,
    )
    body = client.get(URL, headers=hr.headers).text
    assert "Nom-Secret" not in body and "SECRET-" not in body
    # Même verdict que l'écran des échéances du module, hors conducteurs inactifs.
    listed = client.get(f"{API}/workforce/expirations", headers=hr.headers, params={"within_days": 0})
    module = {i["item_id"] for i in _ok(listed, 200) if i["validity"] == "EXPIRED"}
    assert set(licenses) | set(trainings) <= module


def test_failed_inspection_stays_until_a_recorded_follow_up(client: TestClient, api: Api) -> None:
    t = api.tenant()
    hse, ops = api.user(t, "HSE"), api.user(t, "OPS_MANAGER")
    v1, other = _checklist(hse, "AVANT-POSTE"), _checklist(hse, "EXTINCTEURS")
    v2 = _checklist(hse, "AVANT-POSTE", 2)
    _insert(t, v1, v2, other)

    def inspected(
        *results: tuple[HseChecklistTemplate, str, int], vehicle: bool = True
    ) -> list[HseInspection]:
        target: dict[str, Any] = {"target_type": "WORK_AREA", "area_note": "Zone fictive"}
        if vehicle:
            target = {"vehicle_id": uuid.UUID(_vehicle(client, t, "S1"))}
        rows = [
            _inspection(t, "S1", tpl, hse, result=result, performed_at=NOW - timedelta(minutes=age), **target)
            for tpl, result, age in results
        ]
        _insert(t, *rows)
        return rows

    alone = inspected((v1, "FAIL", 60))[0]
    inspected((v1, "PASS", 60))
    inspected((v1, "FAIL", 60), (v2, "PASS", 30))  # même checklist, version suivante : conforme depuis
    before = inspected((v1, "PASS", 90), (v1, "FAIL", 60))[1]
    unrelated = inspected((v1, "FAIL", 60), (other, "PASS", 30))[0]
    area = inspected((v1, "FAIL", 60), (v1, "PASS", 30), vehicle=False)[0]

    def shown() -> set[str]:
        return set(_of(client, hse, "HSE_INSPECTION"))

    ids = {str(i.hse_inspection_id) for i in (alone, before, unrelated, area)}
    assert shown() == ids
    item = _of(client, hse, "HSE_INSPECTION")[str(alone.hse_inspection_id)]
    assert (item["state"], item["severity"], item["due_at"], item["link"]) == (
        "NEW",
        None,
        None,
        f"/hse/inspections/{alone.hse_inspection_id}",
    )
    # L'action corrective créée dans le module HSE vaut suite ; annulée, l'inspection redevient à traiter.
    created = _ok(
        client.post(
            f"{API}/hse/inspections/{alone.hse_inspection_id}/actions",
            headers=hse.headers,
            json={
                "title": "Réparer les freins",
                "owner_user_id": str(ops.user_id),
                "due_date": (NOW + timedelta(days=2)).date().isoformat(),
            },
        )
    )
    assert shown() == ids - {str(alone.hse_inspection_id)}
    _ok(
        client.post(
            f"{API}/hse/corrective-actions/{created['hse_corrective_action_id']}/decision",
            headers={**hse.headers, "If-Match": f'"{created["row_version"]}"'},
            json={"action": "CANCEL", "reason_code": "NO_LONGER_RELEVANT"},
        ),
        200,
    )
    assert shown() == ids


def test_dues_leave_the_list_once_settled(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    due = _due(t, _vehicle(client, t, "S1"))
    _due(t, _vehicle(client, t, "S1"), status="CANCELLED")
    shown = _of(client, ops, "MAINTENANCE_DUE")
    assert {k: (v["state"], v["source_state"], v["code"]) for k, v in shown.items()} == {
        due: ("NEW", "DUE", "DAYS")
    }


def test_quarantine_is_one_signal_per_tracker_until_all_points_are_decided(
    client: TestClient, api: Api
) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    vehicle = _vehicle(client, t, "S1")
    _insert(
        t,
        *(_refused_point(t, "S1", vehicle, "TRACEUR-A", minutes) for minutes in (5, 6, 7)),
        _refused_point(t, "S1", vehicle, "TRACEUR-B", 8),
    )
    shown = _of(client, ops, "GPS_QUARANTINE")
    assert set(shown) == {f"{vehicle}:TRACEUR-A", f"{vehicle}:TRACEUR-B"}
    latest = datetime.fromisoformat(shown[f"{vehicle}:TRACEUR-A"]["occurred_at"])
    assert latest == NOW - timedelta(minutes=5)
    url = f"{API}/vehicles/{vehicle}/gps/quarantine"

    def pending(**params: object) -> list[dict]:  # type: ignore[type-arg]
        resp = client.get(url, headers=ops.headers, params={"pending_only": True, **params})
        assert resp.status_code == 200, resp.text
        return resp.json()  # type: ignore[no-any-return]

    for number, point in enumerate([p for p in pending() if p["device_id"] == "TRACEUR-A"], start=1):
        _ok(
            client.post(
                f"{url}/{point['quarantine_id']}/discard", headers=ops.headers, json={"reason": "Horloge"}
            ),
            200,
        )
        assert (f"{vehicle}:TRACEUR-A" in _of(client, ops, "GPS_QUARANTINE")) == (number < 3)
    # Un point ancien en attente reste accessible derrière des points plus récents déjà rejetés.
    assert [p["device_id"] for p in pending(limit=1)] == ["TRACEUR-B"]
    for limit in (0, -1, 201):
        assert client.get(url, headers=ops.headers, params={"limit": limit}).status_code == 422


def test_deadlines_come_from_the_modules_and_filter_overdue(client: TestClient, api: Api) -> None:
    t = api.tenant(sites=("MINE",))
    ops, chief = api.user(t, "OPS_MANAGER"), api.user(t, "WORKSHOP_CHIEF")
    orders = []
    for _ in range(3):
        body = {
            "vehicle_id": _vehicle(client, t, "MINE"),
            "symptom_code": "ENGINE",
            "priority": "HIGH",
        }
        orders.append(_ok(client.post(f"{API}/work-orders", headers=ops.headers, json=body))["work_order_id"])
    late, planned, undated = orders
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for order, ready in ((late, NOW - timedelta(hours=1)), (planned, NOW + timedelta(days=2))):
            db.execute(
                text("UPDATE work_order SET expected_ready_at = :at WHERE work_order_id = :id"),
                {"at": ready, "id": order},
            )
        db.commit()
    meter = _due(t, _vehicle(client, t, "MINE"), trigger_kind="HOURS", due_on=None, due_meter=Decimal(500))
    dated = _due(t, _vehicle(client, t, "MINE"), due_on=(NOW - timedelta(days=3)).date())
    event = {
        "site_id": str(t.sites["MINE"]),
        "category": "NEAR_MISS",
        "severity": "MEDIUM",
        "title": "Événement fictif",
        "description": "Description fictive de l'événement observé.",
        "occurred_at": (NOW - timedelta(hours=4)).isoformat(),
    }
    incident = _ok(client.post(f"{API}/hse/incidents", headers=ops.headers, json=event))["hse_incident_id"]
    action = _action(t, "MINE", ops, (NOW - timedelta(days=3)).date(), hse_incident_id=uuid.UUID(incident))
    action_id = str(action.hse_corrective_action_id)
    _insert(t, action)

    page = _get(client, ops.headers, page_size=100)
    found = {s["signal_id"]: (s["due_at"] is not None, s["overdue"]) for s in page["items"]}
    assert found == {
        late: (True, True),
        planned: (True, False),
        incident: (False, False),
        undated: (False, False),  # aucune date saisie : ni à l'heure ni en retard
        meter: (False, False),
        dated: (True, True),
        action_id: (True, True),
    }
    overdue = _get(client, chief.headers, overdue_only=True)
    expected = {late, dated, action_id} if _status(overdue)["HSE_ACTION"] == "AVAILABLE" else {late, dated}
    assert {s["signal_id"] for s in overdue["items"]} == expected and overdue["total"] == len(expected)
