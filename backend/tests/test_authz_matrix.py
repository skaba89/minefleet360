"""Tests d'autorisation GÉNÉRÉS depuis authz_matrix.yaml (D-09, MATRICE_RBAC §7.2).

L'oracle vient du YAML et de la table de décision D-05, jamais des décorateurs de routes.
- ST-01 : inventaire route ↔ permission (une route sans permission déclarée fait échouer le build).
- ST-02 : pour chaque route × (rôle, portée) non autorisé → 403 PERMISSION_DENIED, audité.
- Isolation : pour chaque route « item » autorisée, l'identifiant d'un objet d'un autre tenant
  donne un 404 indiscernable d'un UUID inexistant, sans modification.
"""

import re
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.authz.matrix import load_matrix
from app.authz.principal import Grant, Principal, evaluate
from app.cli import change_iot_entitlement
from app.core.clock import SystemClock
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch.mining_report_service import record_draft_readiness
from app.dispatch.mining_tolerance_service import (
    approve_tolerance_qualification,
    propose_tolerance_qualification,
)
from app.hse import inspections as hse_inspections
from app.legal import router as legal_router
from app.legal.malware_scan import ScanVerdict
from tests.conftest import API, Api, TenantFixture

MATRIX = load_matrix()
PARAM = re.compile(r"\{(\w+)\}")
SAMPLE_BODIES: dict[tuple[str, str], dict[str, object]] = {
    # Boucle readiness (Phase 6) : corps valides pour que les refus RBAC (403)
    # s'expriment avant toute validation de service ; les identifiants réels sont
    # inutiles aux cas refusés (l'autorisation précède l'exécution).
    ("POST", "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports"): {
        "tolerance_m": 2.0,
        "tolerance_qualification_id": "00000000-0000-0000-0000-000000000099",
    },
    ("POST", "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/reject"): {
        "stage": "TECHNICAL",
        "reason": "Refus motivé du tour RBAC",
    },
    ("POST", "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/approve"): {
        "stage": "TECHNICAL",
        "reason": "Approbation du tour RBAC",
    },
    ("POST", "/sites/{site_id}/mining/vehicles/{vehicle_id}/profiles/{profile_id}/approve"): {
        "justification": "Approbation du tour RBAC",
    },
    ("POST", "/vehicles/{vehicle_id}/gps/quarantine/{quarantine_id}/discard"): {
        "reason": "Rejet motivé du tour RBAC",
    },
    ("POST", "/sites/{site_id}/mining/tolerance-qualifications"): {
        # Phase 11 : corps littéral bien formé (le tour ne substitue pas les
        # corps) ; un responsable inexistant tombe sur NOT_FOUND avant toute
        # écriture (isolation), les refus RBAC s'expriment avant le service.
        "tolerance_m": 2.0,
        "survey_source": "Campagne topographique RBAC",
        "measurement_method": "GNSS RTK",
        "instrument_precision_m": 0.05,
        "surveyed_on": "2026-11-20",
        "referential_version": "topo-ref-v3",
        "justification": "Levé périmétrique du réseau d'haulage",
        "responsible_user_id": "00000000-0000-0000-0000-000000000098",
    },
    ("POST", "/gps/alerts/{gps_alert_id}/acknowledge"): {},
    # Objectifs par site (lot 17) : retrait sans version antérieure → refus métier après l'autorisation.
    ("POST", "/sites/{site_id}/objectives"): {
        "indicator": "FUEL_DISTRIBUTED",
        "action": "WITHDRAW",
        "expected_version": 0,
        "reason": "Tour RBAC",
    },
    ("POST", "/iot/gateways/{gateway_id}/credentials"): {"expires_in_days": 1},
    ("POST", "/iot/wheel-bindings"): {
        "sensor_id": "00000000-0000-4000-8000-0000000000ab",
        "vehicle_id": "00000000-0000-4000-8000-0000000000ac",
        "position_code": "AV-G",
        "valid_from": "2026-12-01T00:00:00Z",
    },
    ("POST", "/iot/wheel-bindings/{binding_id}/close"): {
        "valid_to": "2026-12-01T00:00:00Z",
        "reason": "OTHER",
    },
    ("POST", "/iot/review-decisions"): {
        "measurement_id": "00000000-0000-4000-8000-0000000000aa",
        "review_code": "LOW_PRESSURE",
        "action": "QUALIFIED",
        "note": "Qualification du tour RBAC",
    },
    ("PUT", "/sites/{site_id}/gps-policy"): {"speed_limit_kmh": 40},
    ("PUT", "/me/alert-notifications"): {"email_enabled": False, "sms_enabled": False},
    ("POST", "/fuel/pumps/{fuel_pump_id}/anomaly-cases"): {
        "start_reading_id": "00000000-0000-4000-8000-000000000011",
        "end_reading_id": "00000000-0000-4000-8000-000000000012",
    },
    ("POST", "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/events"): {
        "event_type": "ACKNOWLEDGED",
        "justification": "Contrôle documentaire requis",
    },
    ("POST", "/fuel/anomaly-cases/{fuel_pump_anomaly_case_id}/assignments"): {
        "assignee_user_id": "00000000-0000-4000-8000-000000000013",
    },
    # P9-08 : transitions sur une version périmée → 409 après l'autorisation, sans écriture.
    ("POST", "/data-quality/anomalies/{data_quality_anomaly_id}/transitions"): {
        "action": "START",
        "version": 99,
    },
    ("POST", "/data-quality/anomalies/{data_quality_anomaly_id}/assignments"): {
        "assignee_user_id": "00000000-0000-4000-8000-000000000014",
        "version": 99,
    },
    ("POST", "/data-quality/anomalies/scan"): {"site_id": "00000000-0000-4000-8000-000000000015"},
    ("POST", "/data-quality/thresholds"): {
        "check_code": "GPS_WITHOUT_ASSIGNMENT",
        "parameter_code": "tolerance_minutes",
        "value": None,
        "reason": "Tour RBAC sans effet",
    },
    ("POST", "/vehicles/{vehicle_id}/gps/tracker"): {"device_id": "gps-test"},
    ("POST", "/drivers/{driver_id}/gps-account"): {"user_account_id": None},
    ("POST", "/me/gps/shares/{share_id}/positions"): {
        "latitude": 9.5,
        "longitude": -13.7,
        "accuracy_m": 10,
        "recorded_at": "2026-01-01T10:00:00+00:00",
    },
    ("PATCH", "/sites/{site_id}"): {"name": "Nom modifié"},
    ("PATCH", "/users/{user_id}"): {"display_name": "Nom-Test modifié"},
    ("PATCH", "/tenant"): {"display_name": "Nom modifié"},
    ("PATCH", "/vehicles/{vehicle_id}"): {"notes": "Note fictive"},
    ("POST", "/vehicles/{vehicle_id}/status"): {"status": "IN_MAINTENANCE"},
    ("POST", "/vehicles/{vehicle_id}/retire"): {"reason_code": "END_OF_LIFE"},
    ("PATCH", "/drivers/{driver_id}"): {"last_name": "Nom-Test"},
    ("POST", "/drivers/{driver_id}/status"): {"status": "UNAVAILABLE", "unavailability_reason": "LEAVE"},
    ("POST", "/drivers/{driver_id}/licenses"): {
        "license_number": "PERMIS-FICTIF-9999",
        "category_code": "C",
        "issue_date": "2020-01-01",
        "expiry_date": "2030-01-01",
    },
    ("PATCH", "/driver-licenses/{license_id}"): {"status_note": "Note fictive"},
    ("POST", "/drivers/{driver_id}/qualifications"): {
        "qualification_type": "SAFETY_TRAINING",
        "valid_from": "2024-01-01",
    },
    ("POST", "/driver-qualifications/{qualification_id}/revoke"): {"status": "SUSPENDED"},
    ("POST", "/vehicle-assignments/{vehicle_assignment_id}/suspend"): {"reason_code": "WEATHER"},
    ("POST", "/vehicle-assignments/{vehicle_assignment_id}/complete"): {},
    ("POST", "/vehicle-assignments/{vehicle_assignment_id}/cancel"): {"reason_code": "PLAN_CHANGED"},
    ("PATCH", "/site-locations/{site_location_id}"): {"name": "Lieu modifié"},
    ("PATCH", "/materials/{material_id}"): {"name": "Matière modifiée"},
    ("POST", "/contract-tariffs"): {
        "contract_id": "00000000-0000-0000-0000-000000000001",
        "basis": "TONNE",
        "unit_price": "25000.0000",
        "currency": "GNF",
        "valid_from": "2026-01-01",
    },
    ("POST", "/costs/budgets"): {
        "site_id": "00000000-0000-0000-0000-000000000001",
        "month": "2026-01",
        "component": "FUEL",
        "amount": "1000.00",
        "currency": "GNF",
    },
    ("POST", "/subcontractors"): {"code": "ST-RBAC", "legal_name": "Société fictive de transport"},
    ("PATCH", "/subcontractors/{subcontractor_id}"): {"notes": "Note fictive"},
    ("POST", "/missions/{mission_id}/events"): {"event_type": "SUSPENDED", "reason_code": "WEATHER"},
    ("POST", "/vehicles/{vehicle_id}/meter-readings"): {"meter_kind": "ODOMETER_KM", "value": 10},
    ("POST", "/vehicles/{vehicle_id}/meter-resets"): {
        "meter_kind": "ODOMETER_KM",
        "value": 1,
        "reset_reason": "METER_REPLACED",
    },
    ("POST", "/vehicles/{vehicle_id}/documents"): {
        "doc_type": "SITE_ACCESS_PERMIT",
        "reference": "ACCES-FICTIF-1",
        "valid_until": "2030-01-01",
    },
    ("PUT", "/vehicle-categories/{category_id}/required-documents"): {"doc_types": ["INSURANCE"]},
    ("POST", "/vehicle-documents/{vehicle_document_id}/withdraw"): {"reason_code": "ENTRY_ERROR"},
    ("POST", "/part-replenishments/{replenishment_id}/decision"): {"action": "APPROVE", "note": "Revu"},
    ("POST", "/work-orders/{work_order_id}/decision"): {"action": "APPROVE"},
    ("POST", "/work-orders/{work_order_id}/progress"): {"action": "NOTE", "diagnosis": "Diagnostic fictif"},
    ("POST", "/work-orders/{work_order_id}/labour"): {"minutes": 10, "performed_on": "2026-01-01"},
    ("POST", "/fuel/tanks"): {
        "site_id": "00000000-0000-0000-0000-000000000001",
        "code": "CUVE-TEST",
        "fuel_type": "DIESEL",
        "capacity_liters": 10000,
    },
    ("POST", "/fuel/pumps"): {
        "fuel_tank_id": "00000000-0000-0000-0000-000000000001",
        "code": "POMPE-TEST",
        "name": "Pompe test",
    },
    ("PUT", "/fuel/pumps/{fuel_pump_id}/anomaly-tolerance"): {
        "tolerance_liters": 5,
        "tolerance_percent": 1,
    },
    ("POST", "/fuel/pumps/{fuel_pump_id}/meter-readings"): {
        "cumulative_liters": 100,
        "measured_at": "2026-10-29T10:00:00+00:00",
        "source": "MANUAL",
        "source_reference": "RELEVE-TEST-1",
    },
    ("POST", "/fuel/tanks/{fuel_tank_id}/receipts"): {
        "liters": 100,
        "reference": "BL-FICTIF-1",
        "occurred_at": "2026-10-29T10:00:00+00:00",
    },
    ("POST", "/fuel/tanks/{fuel_tank_id}/threshold"): {"low_stock_threshold_liters": 500},
    ("POST", "/fuel/tanks/{fuel_tank_id}/stocktakes"): {
        "counted_liters": 100,
        "reference": "INV-TEST-1",
        "reason_code": "MEASUREMENT",
        "occurred_at": "2026-10-29T10:00:00+00:00",
    },
    ("POST", "/fuel/issues"): {
        "fuel_tank_id": "00000000-0000-0000-0000-000000000001",
        "vehicle_id": "00000000-0000-0000-0000-000000000002",
        "driver_id": "00000000-0000-0000-0000-000000000003",
        "liters": 20,
        "requested_at": "2026-01-01T10:00:00+00:00",
    },
    ("POST", "/fuel/issues/{fuel_issue_id}/decision"): {"decision": "APPROVED"},
    ("POST", "/fuel/issues/{fuel_issue_id}/consumption-reviews"): {
        "meter_kind": "HOUR_METER",
        "outcome": "EXPLAINED",
        "comment": "Commentaire fictif",
    },
    ("POST", "/fuel/purchases/{fuel_purchase_order_id}/decision"): {"decision": "APPROVED"},
    ("POST", "/fuel/purchases/{fuel_purchase_order_id}/receipts"): {
        "liters": 100,
        "delivery_reference": "BL-ACHAT-FICTIF-1",
        "occurred_at": "2026-10-29T10:00:00+00:00",
    },
    ("POST", "/hse/incidents/{hse_incident_id}/transition"): {"action": "START_INVESTIGATION"},
    ("POST", "/hse/incidents/{hse_incident_id}/actions"): {
        "title": "Action fictive",
        "owner_user_id": "00000000-0000-0000-0000-000000000001",
        "due_date": "2099-01-01",
    },
    ("POST", "/hse/corrective-actions/{hse_corrective_action_id}/complete"): {
        "completion_note": "Réalisation fictive vérifiable",
    },
    ("POST", "/hse/corrective-actions/{hse_corrective_action_id}/decision"): {"action": "VERIFY"},
    ("POST", "/hse/inspections/{hse_inspection_id}/actions"): {
        "title": "Action fictive",
        "owner_user_id": "00000000-0000-0000-0000-000000000001",
        "due_date": "2099-01-01",
    },
    ("POST", "/tyres/{tyre_id}/inspections"): {"tread_mm": "50.0"},
    ("POST", "/tyres/{tyre_id}/scrap"): {"reason_code": "AGE"},
    ("POST", "/tyres/{tyre_id}/repair"): {"action": "SEND"},
    # P10-A : corps valides pour que l'isolation (404) s'exprime avant la validation du corps.
    ("POST", "/tyres/{tyre_id}/mount"): {
        "vehicle_id": "00000000-0000-0000-0000-0000000000ab",
        "position_code": "AV-G",
        "odometer_km": "1000.0",
    },
    ("POST", "/tyres/{tyre_id}/dismount"): {"reason_code": "ROTATION", "odometer_km": "1000.0"},
    ("POST", "/preventive-plans/{plan_id}/suspend"): {"reason": "Suspension fictive du plan"},
    ("POST", "/preventive-plans/{plan_id}/revise"): {
        "vehicle_id": "00000000-0000-0000-0000-0000000000aa",
        "code": "PLAN-RBAC-V2",
        "days_interval": 30,
    },
    ("POST", "/preventive-declarations/{declaration_id}/decide"): {"decision": "APPROVE"},
    # Les approbations de compteurs sont optionnelles : corps minimal valable.
    ("POST", "/work-orders/{work_order_id}/complete-preventive"): {},
    ("POST", "/weighing-tickets/{weighing_ticket_id}/approve"): {},
    ("POST", "/weighing-tickets/{weighing_ticket_id}/void"): {"reason_code": "ENTRY_ERROR"},
    ("POST", "/weighing-tickets/{weighing_ticket_id}/correct"): {
        "weighbridge_location_id": str(uuid.uuid4()),
        "ticket_number": "T-CORR-1",
        "weighed_at": "2026-01-01T10:00:00+00:00",
        "gross_kg": 50000,
        "tare_kg": 20000,
        "reason_code": "ENTRY_ERROR",
    },
}


# Paramètres de requête obligatoires ({nom} remplacé par l'identifiant de l'objet du monde de test).
SAMPLE_QUERIES: dict[tuple[str, str], dict[str, str]] = {
    ("GET", "/iot/sensors/{sensor_id}/history"): {
        "start": "2026-12-01T00:00:00Z",
        "end": "2026-12-02T00:00:00Z",
    },
    ("GET", "/iot/sensors/{sensor_id}/reviews"): {
        "start": "2026-12-01T00:00:00Z",
        "end": "2026-12-02T00:00:00Z",
    },
    ("GET", "/iot/sensors/{sensor_id}/review-decisions"): {
        "start": "2026-12-01T00:00:00Z",
        "end": "2026-12-02T00:00:00Z",
    },
    ("GET", "/iot/sensors/{sensor_id}/review-states"): {
        "start": "2026-12-01T00:00:00Z",
        "end": "2026-12-02T00:00:00Z",
    },
    ("GET", "/vehicles/{vehicle_id}/gps/track"): {"purpose": "SECURITY"},
    ("GET", "/sites/{site_id}/objectives/evaluation"): {
        "from": "2026-12-01T00:00:00Z",
        "to": "2026-12-02T00:00:00Z",
    },
    ("GET", "/gps/geofence-events"): {"purpose": "SECURITY", "site_id": "{site_id}"},
    # Copilote (P11-05) : la question, identifiant du registre, est obligatoire.
    ("GET", "/copilot/ask"): {"question": "DATA_INCONSISTENCIES"},
    # API analytique (P11-11, rotations P12-12) : période en jours locaux, obligatoire.
    **{
        ("GET", f"/analytics/{fact}{suffix}"): {"from": "2026-12-01", "to": "2026-12-07"}
        for fact in ("production", "fuel", "maintenance", "availability", "rotations")
        for suffix in ("", "/export")
    },
    # Nœuds inconnus → aperçu explicite « indisponible » (200 found=false) ; fenêtre littérale valide.
    ("GET", "/sites/{site_id}/mining/revisions/{revision_id}/route-preview"): {
        "origin_id": "{origin}",
        "destination_id": "{destination}",
        "departure": "2026-11-20T08:00:00Z",
        "horizon": "2026-11-20T09:00:00Z",
    },
}


# P10-A : sans ces rôles, 15 routes « item » (HSE, atelier, pneumatiques, publication readiness)
# n'avaient aucun test d'isolation inter-tenant (aucun des quatre rôles historiques ne les porte).
EXTRA_FOREIGN_ROLES = (
    "WORKSHOP_CHIEF",
    "HSE",
    "DIRECTION",
    "MECHANIC",
    "STOREKEEPER",
    "FINANCE",
    "FUEL_MANAGER",
)


@dataclass(frozen=True)
class Persona:
    role: str
    scope: str
    headers: dict[str, str]

    @property
    def label(self) -> str:
        return f"{self.role}/{self.scope}"


@dataclass
class World:
    a: TenantFixture
    b: TenantFixture
    personas: list[Persona]
    b_personas: dict[str, Persona]
    a_objects: dict[str, uuid.UUID]
    # P10-A : un persona par rôle habilité seulement sur le site S2 de la société A (étape 3, 404).
    s2_personas: dict[str, Persona] = field(default_factory=dict)


@pytest.fixture(scope="module")
def world(api: Api, client: TestClient) -> Iterator[World]:
    a, b = api.tenant(), api.tenant()
    personas = [Persona("PLATFORM_ADMIN", "PLATFORM", api.platform())]
    for code, role in MATRIX.roles.items():
        if role.tenant_kind != "CUSTOMER":
            continue
        for scope in role.allowed_scopes:
            account = api.user(a, code, scope, "S1" if scope == "SITE" else None)
            personas.append(Persona(code, scope, account.headers))
    b_personas = {
        "TENANT_ADMIN": Persona("TENANT_ADMIN", "TENANT", b.admin.headers),
        "AUDITOR": Persona("AUDITOR", "TENANT", api.user(b, "AUDITOR").headers),
        "HR": Persona("HR", "TENANT", api.user(b, "HR").headers),
        "OPS_MANAGER": Persona("OPS_MANAGER", "TENANT", api.user(b, "OPS_MANAGER").headers),
    }
    # P10-A : rôles métier de la société B, pour les routes que les quatre rôles ci-dessus ne
    # portent pas (HSE, atelier, pneumatiques, direction, finance, carburant).
    for code in EXTRA_FOREIGN_ROLES:
        b_personas[code] = Persona(code, "TENANT", api.user(b, code).headers)
    # P10-A (MATRICE_RBAC §7.2, profil « SITE sur un autre site ») : créés avant l'abonnement du
    # monde, dont le plan plafonne ensuite le nombre de comptes.
    s2_personas = {
        code: Persona(code, "SITE", api.user(a, code, "SITE", "S2").headers)
        for code, role in MATRIX.roles.items()
        if role.tenant_kind == "CUSTOMER" and "SITE" in role.allowed_scopes
    }
    hr = api.user(a, "HR")
    assignment = client.get(
        f"{API}/role-assignments", headers=a.admin.headers, params={"user_id": str(hr.user_id)}
    ).json()["items"][0]["user_role_assignment_id"]
    event = client.get(f"{API}/audit-events", headers=a.admin.headers).json()["items"][0]["audit_event_id"]
    category = client.get(f"{API}/vehicle-categories", headers=a.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    vehicle = client.post(
        f"{API}/vehicles",
        headers=a.admin.headers,
        json={"site_id": str(a.sites["S1"]), "vehicle_category_id": category, "fleet_number": "PARC-001"},
    ).json()["vehicle_id"]
    driver = client.post(
        f"{API}/drivers",
        headers=hr.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "employee_number": "MAT-001",
            "last_name": "Nom-Test",
            "first_name": "A",
        },
    ).json()["driver_id"]
    license_id = client.post(
        f"{API}/drivers/{driver}/licenses",
        headers=hr.headers,
        json=SAMPLE_BODIES[("POST", "/drivers/{driver_id}/licenses")],
    ).json()["driver_license_id"]
    qualification = client.post(
        f"{API}/drivers/{driver}/qualifications",
        headers=hr.headers,
        json={
            "qualification_type": "DRIVING_AUTHORIZATION",
            "vehicle_category_id": category,
            "valid_from": "2024-01-01",
        },
    ).json()["driver_qualification_id"]
    ops = next(p for p in personas if p.role == "OPS_MANAGER" and p.scope == "TENANT")
    vehicle_assignment = client.post(
        f"{API}/vehicle-assignments",
        headers=ops.headers,
        json={
            "vehicle_id": vehicle,
            "driver_id": driver,
            "valid_from": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
    )
    assert vehicle_assignment.status_code == 201, vehicle_assignment.text
    places = [
        client.post(
            f"{API}/site-locations",
            headers=a.admin.headers,
            json={"site_id": str(a.sites["S1"]), "code": code, "name": f"Lieu {code}", "kind": kind},
        ).json()["site_location_id"]
        for code, kind in (("FOSSE-1", "LOADING_POINT"), ("VERSE-1", "DUMP_POINT"))
    ]
    material = client.post(
        f"{API}/materials", headers=a.admin.headers, json={"code": "BAUX", "name": "Bauxite"}
    ).json()["material_id"]
    mission = client.post(
        f"{API}/missions",
        headers=ops.headers,
        json={
            "vehicle_assignment_id": vehicle_assignment.json()["vehicle_assignment_id"],
            "origin_location_id": places[0],
            "destination_location_id": places[1],
            "material_id": material,
            "planned_start": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
    )
    assert mission.status_code == 201, mission.text
    weighing_ticket = _weighed_rotation(client, a, hr, ops, category, places, material)
    document = client.post(
        f"{API}/vehicles/{vehicle}/documents",
        headers=a.admin.headers,
        json={"doc_type": "ROAD_PERMIT", "reference": "RP-FICTIF-1", "valid_until": "2030-01-01"},
    )
    assert document.status_code == 201, document.text
    # Chaîne préventive complète (P1 item 5 — les routes préventives sont couvertes par ST-02) :
    # plan → déclaration approuvée quatre-yeux → échéance due → OT préventif planifié → APPROVE
    # → ASSIGN → START → SUBMIT → QC_PASS par un non-exécutant (RM-114). L'OT clôturé alimente
    # le GET de contexte de finalisation ; les échéances et l'OT servent aux tests d'isolation.
    chief = next(p for p in personas if p.role == "WORKSHOP_CHIEF" and p.scope == "TENANT")
    mechanic = api.user(a, "MECHANIC", "SITE", "S1")
    preventive_plan = client.post(
        f"{API}/preventive-plans",
        headers=ops.headers,
        json={"vehicle_id": vehicle, "code": "RBAC-PREV", "days_interval": 30},
    )
    assert preventive_plan.status_code == 201, preventive_plan.text
    declared = client.post(
        f"{API}/preventive-declarations",
        headers=ops.headers,
        json={
            "vehicle_id": vehicle,
            "plan_code": "RBAC-PREV",
            "knowledge": "KNOWN",
            "serviced_at": (datetime.now(UTC) - timedelta(days=40)).isoformat(),
        },
    )
    assert declared.status_code == 201, declared.text
    decided = client.post(
        f"{API}/preventive-declarations/{declared.json()['service_declaration_id']}/decide",
        headers=chief.headers,
        json={"decision": "APPROVE"},
    )
    assert decided.status_code == 200, decided.text
    evaluated = client.post(
        f"{API}/preventive-dues/evaluate",
        headers=chief.headers,
        json={"site_id": str(a.sites["S1"])},
    )
    assert evaluated.status_code == 200, evaluated.text
    due = next(
        item
        for item in client.get(
            f"{API}/preventive-dues", headers=chief.headers, params={"status": "DUE"}
        ).json()["items"]
        if item["vehicle_id"] == vehicle
    )
    scheduled = client.post(
        f"{API}/preventive-dues/{due['maintenance_due_id']}/schedule", headers=chief.headers
    )
    assert scheduled.status_code == 200, scheduled.text
    work_order_id = uuid.UUID(scheduled.json()["work_order_id"])
    work_order_url = f"{API}/work-orders/{work_order_id}"
    for action, extra in (
        ("APPROVE", {}),
        ("ASSIGN", {"assigned_to": str(mechanic.user_id)}),
    ):
        version = client.get(work_order_url, headers=chief.headers).headers["ETag"]
        decided_ot = client.post(
            f"{work_order_url}/decision",
            headers={**ops.headers, "If-Match": version},
            json={"action": action, **extra},
        )
        assert decided_ot.status_code == 200, decided_ot.text
    for action, extra in (
        ("START", {}),
        ("SUBMIT", {"work_done": "Entretien préventif fictif réalisé et vérifié"}),
    ):
        version = client.get(work_order_url, headers=chief.headers).headers["ETag"]
        progressed = client.post(
            f"{work_order_url}/progress",
            headers={**chief.headers, "If-Match": version},
            json={"action": action, **extra},
        )
        assert progressed.status_code == 200, progressed.text
    version = client.get(work_order_url, headers=chief.headers).headers["ETag"]
    released = client.post(
        f"{work_order_url}/decision",
        headers={**ops.headers, "If-Match": version},
        json={"action": "QC_PASS"},
    )
    assert released.status_code == 200, released.text
    fuel_tank = client.post(
        f"{API}/fuel/tanks",
        headers=a.admin.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "code": "CUVE-RBAC",
            "fuel_type": "DIESEL",
            "capacity_liters": 10000,
        },
    )
    assert fuel_tank.status_code == 201, fuel_tank.text
    fuel_pump = client.post(
        f"{API}/fuel/pumps",
        headers=a.admin.headers,
        json={
            "fuel_tank_id": fuel_tank.json()["fuel_tank_id"],
            "code": "POMPE-RBAC",
            "name": "Pompe RBAC",
        },
    )
    assert fuel_pump.status_code == 201, fuel_pump.text
    readings = []
    for number, minutes in ((100, 10), (120, 5)):
        response = client.post(
            f"{API}/fuel/pumps/{fuel_pump.json()['fuel_pump_id']}/meter-readings",
            headers=a.admin.headers,
            json={
                "cumulative_liters": number,
                "measured_at": (datetime.now(UTC) - timedelta(minutes=minutes)).isoformat(),
                "source": "MANUAL",
                "source_reference": f"RBAC-READ-{number}",
            },
        )
        assert response.status_code == 201, response.text
        readings.append(response.json()["fuel_pump_meter_reading_id"])
    anomaly = client.post(
        f"{API}/fuel/pumps/{fuel_pump.json()['fuel_pump_id']}/anomaly-cases",
        headers=a.admin.headers,
        json={"start_reading_id": readings[0], "end_reading_id": readings[1]},
    )
    assert anomaly.status_code == 201, anomaly.text
    # P9-08 : anomalie de qualité suivie sur S1 (PARC-001 n'a pas de charge utile), lue par tous les rôles
    # de `supervision.quality.read` puisque son contrôle relève de `fleet.vehicle.read`.
    scanned = client.post(
        f"{API}/data-quality/anomalies/scan", headers=a.admin.headers, json={"site_id": str(a.sites["S1"])}
    )
    assert scanned.status_code == 200, scanned.text
    dq_anomaly = client.get(
        f"{API}/data-quality/anomalies",
        headers=a.admin.headers,
        params={"check_code": "VEHICLE_WITHOUT_RATED_PAYLOAD", "site_id": str(a.sites["S1"])},
    ).json()["items"][0]["anomaly_id"]
    hse = next(p for p in personas if p.role == "HSE" and p.scope == "TENANT")
    incident = client.post(
        f"{API}/hse/incidents",
        headers=ops.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "category": "NEAR_MISS",
            "severity": "LOW",
            "title": "Presque-accident fictif",
            "description": "Description fictive de l'événement observé.",
            "occurred_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
        },
    )
    assert incident.status_code == 201, incident.text
    incident_id = incident.json()["hse_incident_id"]
    owners = client.get(f"{API}/hse/incidents/{incident_id}/action-owners", headers=hse.headers).json()
    corrective = client.post(
        f"{API}/hse/incidents/{incident_id}/actions",
        headers=hse.headers,
        json={
            "title": "Action fictive",
            "owner_user_id": owners[0]["user_account_id"],
            "due_date": "2099-01-01",
        },
    )
    assert corrective.status_code == 201, corrective.text
    tyre = client.post(
        f"{API}/tyres",
        headers=next(p for p in personas if p.role == "WORKSHOP_CHIEF" and p.scope == "TENANT").headers,
        json={
            "site_id": str(a.sites["S1"]),
            "serial_number": "SN-RBAC-1",
            "brand": "MarqueFictive",
            "model": "Minier",
            "size": "27.00R49",
            "category": "DRIVE",
            "initial_tread_mm": "80.0",
            "scrap_tread_mm": "10.0",
        },
    )
    assert tyre.status_code == 201, tyre.text
    # Preuve photo HSE-2 : stockage privé et antivirus simulés pour toute la durée du module.
    evidence_store: dict[str, bytes] = {}
    patcher = pytest.MonkeyPatch()
    patcher.setattr(
        hse_inspections,
        "build_evidence_store",
        lambda _settings: SimpleNamespace(
            put=lambda *, key, content, content_type="": evidence_store.__setitem__(key, content),
            get=lambda *, key: evidence_store[key],
        ),
    )
    patcher.setattr(
        hse_inspections,
        "build_evidence_scanner",
        lambda _settings: SimpleNamespace(scan=lambda _c: ScanVerdict.CLEAN),
    )
    template = client.post(
        f"{API}/hse/checklist-templates",
        headers=hse.headers,
        json={
            "code": "RBAC-PRE",
            "name": "Prise de poste fictive",
            "target_type": "PRE_SHIFT",
            "items": [{"key": "epi", "label": "EPI portés", "critical": True}],
        },
    )
    assert template.status_code == 201, template.text
    inspection = client.post(
        f"{API}/hse/inspections",
        headers=hse.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "hse_checklist_template_id": template.json()["hse_checklist_template_id"],
            "performed_at": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
            "answers": [{"item_key": "epi", "result": "NON_COMPLIANT", "comment": "Casque absent"}],
        },
    )
    assert inspection.status_code == 201, inspection.text
    evidence = client.post(
        f"{API}/hse/inspections/{inspection.json()['hse_inspection_id']}/evidence",
        headers={**hse.headers, "Content-Type": "image/png"},
        content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 16,
    )
    assert evidence.status_code == 201, evidence.text
    plan = client.post(
        f"{API}/platform/saas-plans",
        headers=api.platform(),
        json={"code": "RBAC_PLAN", "name": "Plan RBAC", "status": "ACTIVE", "max_users": 5},
    )
    assert plan.status_code == 201, plan.text
    # Lot 2 SaaS : un abonnement vivant sur la société A, cible du GET /tenant/subscription
    # et de l'historique plateforme généré par ST02.
    subscription = client.post(
        f"{API}/platform/tenants/{a.tenant_id}/subscriptions",
        headers=api.platform(),
        json={"plan_id": plan.json()["plan_id"], "notes": "Abonnement RBAC"},
    )
    assert subscription.status_code == 201, subscription.text
    # Cycle documentaire juridique : un contrat brouillon de la société A, cible du
    # GET /legal-contracts/{contract_id}/documents (états des justificatifs exposés à l'UI).
    contract = client.post(
        f"{API}/legal-contracts",
        headers=a.admin.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "reference": "CTR-RBAC-1",
            "title": "Contrat RBAC",
            "contract_type": "SUPPLIER",
            "counterparty_name": "Contrepartie RBAC",
        },
    )
    assert contract.status_code == 201, contract.text
    # Lot 3 SaaS : une facture DRAFT de la société A, cible des GET plateforme et société (ST02)
    # et de la route de détail (isolation inter-tenant indiscernable d'un 404).
    invoice = client.post(
        f"{API}/platform/tenants/{a.tenant_id}/invoices",
        headers=api.platform(),
        json={
            "tax_rate_bp": 1800,
            "lines": [
                {"description": "Abonnement MineFleet 360 — RBAC", "quantity": 1, "unit_price_gnf": 12000000}
            ],
        },
    )
    assert invoice.status_code == 201, invoice.text
    # Boucle readiness (Phase 6) : cibles des routes readiness du tour RBAC
    # (révision propre, qualification approuvée quatre-yeux, rapport enregistré).
    mining_revision, mining_report, tolerance_qualification = _mining_world(client, a, ops, hse)
    assert change_iot_entitlement(a.tenant_id, True, "RBAC IoT fixture", True) == 0
    manufacturer = client.post(f"{API}/iot/manufacturers", headers=a.admin.headers, json={"name": "RBAC OEM"})
    assert manufacturer.status_code == 201, manufacturer.text
    manufacturer_id = manufacturer.json()["manufacturer_id"]
    gateway = client.post(
        f"{API}/iot/gateways",
        headers=a.admin.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "manufacturer_id": manufacturer_id,
            "external_id": "RBAC-G1",
            "model": "Demo",
            "source_kind": "SIMULATED",
        },
    )
    assert gateway.status_code == 201, gateway.text
    sensor = client.post(
        f"{API}/iot/sensors",
        headers=a.admin.headers,
        json={
            "gateway_id": gateway.json()["gateway_id"],
            "manufacturer_id": manufacturer_id,
            "external_id": "RBAC-S1",
            "model": "Demo",
            "sensor_kind": "TPMS",
        },
    )
    assert sensor.status_code == 201, sensor.text
    physical_gateway = client.post(
        f"{API}/iot/gateways",
        headers=a.admin.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "manufacturer_id": manufacturer_id,
            "external_id": "RBAC-G2",
            "model": "Fictif",
            "source_kind": "PHYSICAL",
        },
    )
    assert physical_gateway.status_code == 201, physical_gateway.text
    machine_credential = client.post(
        f"{API}/iot/gateways/{physical_gateway.json()['gateway_id']}/credentials",
        headers=a.admin.headers,
        json={"expires_in_days": 1},
    )
    assert machine_credential.status_code == 201, machine_credential.text
    binding = client.post(
        f"{API}/iot/wheel-bindings",
        headers=a.admin.headers,
        json={
            "sensor_id": sensor.json()["sensor_id"],
            "vehicle_id": vehicle,
            "position_code": "AV-G",
            "valid_from": (datetime.now(UTC) - timedelta(minutes=5)).isoformat(),
        },
    )
    assert binding.status_code == 201, binding.text
    extra = _p10a_objects(client, a, ops, fuel_tank.json()["fuel_tank_id"])
    objects = {
        **extra,
        # P10-A : identifiants homonymes d'entités distinctes (voir ROUTE_OBJECT_ALIASES).
        "preventive_plan_id": uuid.UUID(preventive_plan.json()["maintenance_plan_id"]),
        "declaration_id": uuid.UUID(declared.json()["service_declaration_id"]),
        "due_id": uuid.UUID(due["maintenance_due_id"]),
        "tolerance_qualification_id": tolerance_qualification,
        "gateway_id": uuid.UUID(gateway.json()["gateway_id"]),
        "physical_gateway_id": uuid.UUID(physical_gateway.json()["gateway_id"]),
        "credential_id": uuid.UUID(machine_credential.json()["credential_id"]),
        "manufacturer_id": uuid.UUID(manufacturer_id),
        "sensor_id": uuid.UUID(sensor.json()["sensor_id"]),
        "binding_id": uuid.UUID(binding.json()["binding_id"]),
        "subscription_id": uuid.UUID(subscription.json()["subscription_id"]),
        "invoice_id": uuid.UUID(invoice.json()["invoice_id"]),
        "template_id": uuid.UUID(template.json()["hse_checklist_template_id"]),
        "hse_inspection_id": uuid.UUID(inspection.json()["hse_inspection_id"]),
        "hse_evidence_id": uuid.UUID(evidence.json()["hse_evidence_id"]),
        "tyre_id": uuid.UUID(tyre.json()["tyre_id"]),
        "hse_incident_id": uuid.UUID(incident_id),
        "hse_corrective_action_id": uuid.UUID(corrective.json()["hse_corrective_action_id"]),
        "work_order_id": work_order_id,
        "vehicle_document_id": uuid.UUID(document.json()["vehicle_document_id"]),
        "weighing_ticket_id": weighing_ticket,
        "site_location_id": uuid.UUID(places[0]),
        "material_id": uuid.UUID(material),
        "mission_id": uuid.UUID(mission.json()["mission_id"]),
        "vehicle_assignment_id": uuid.UUID(vehicle_assignment.json()["vehicle_assignment_id"]),
        "vehicle_id": uuid.UUID(vehicle),
        "category_id": uuid.UUID(category),
        "driver_id": uuid.UUID(driver),
        "license_id": uuid.UUID(license_id),
        "qualification_id": uuid.UUID(qualification),
        "site_id": a.sites["S1"],
        "user_id": hr.user_id,
        "assignment_id": uuid.UUID(assignment),
        "event_id": uuid.UUID(event),
        "tenant_id": a.tenant_id,
        "fuel_tank_id": uuid.UUID(fuel_tank.json()["fuel_tank_id"]),
        "fuel_pump_id": uuid.UUID(fuel_pump.json()["fuel_pump_id"]),
        "fuel_pump_anomaly_case_id": uuid.UUID(anomaly.json()["fuel_pump_anomaly_case_id"]),
        "data_quality_anomaly_id": uuid.UUID(dq_anomaly),
        # Lot 1 SaaS : un plan de la plateforme, cible du GET /platform/saas-plans/{plan_id}.
        "plan_id": uuid.UUID(plan.json()["plan_id"]),
        # Cycle documentaire juridique : le contrat de la société A (liste des justificatifs).
        "contract_id": uuid.UUID(contract.json()["contract_id"]),
        "revision_id": mining_revision,
        "report_id": mining_report,
    }
    yield World(a, b, personas, b_personas, objects, s2_personas)
    patcher.undo()


def _p10a_objects(  # type: ignore[no-untyped-def]
    client: TestClient, a: TenantFixture, ops, fuel_tank: str
) -> dict[str, uuid.UUID]:
    """P10-A : objets réels des routes « item » jusque-là appelées avec un UUID aléatoire.

    Sans eux, les tests d'isolation de ces routes étaient vacants (un UUID inexistant donne 404
    quel que soit le contrôle d'accès). Tous sont rattachés à la société A et au site S1.
    """
    subcontractor = client.post(
        f"{API}/subcontractors",
        headers=a.admin.headers,
        json={"code": "ST-P10A", "legal_name": "Sous-traitant fictif P10-A"},
    )
    assert subcontractor.status_code == 201, subcontractor.text
    geofence = client.post(
        f"{API}/geofences",
        headers=ops.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "code": "ZONE-P10A",
            "name": "Zone fictive P10-A",
            "kind": "LOADING_AREA",
            "coordinates": [(-13.710, 9.500), (-13.700, 9.500), (-13.700, 9.510), (-13.710, 9.510)],
        },
    )
    assert geofence.status_code == 201, geofence.text
    supplier = client.post(
        f"{API}/fuel/suppliers",
        headers=a.admin.headers,
        json={"site_id": str(a.sites["S1"]), "code": "FOURN-P10A", "name": "Fournisseur fictif"},
    )
    assert supplier.status_code == 201, supplier.text
    purchase = client.post(
        f"{API}/fuel/purchases",
        headers=a.admin.headers,
        json={
            "fuel_supplier_id": supplier.json()["fuel_supplier_id"],
            "fuel_tank_id": fuel_tank,
            "reference": "BC-P10A-1",
            "quantity_liters": "1000.000",
            "unit_price": "12000.00",
            "currency": "GNF",
            "ordered_at": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
        },
    )
    assert purchase.status_code == 201, purchase.text
    receipt = client.post(
        f"{API}/fuel/tanks/{fuel_tank}/receipts",
        headers=a.admin.headers,
        json={"liters": 500, "reference": "BL-P10A-1", "occurred_at": _past(2)},
    )
    assert receipt.status_code == 201, receipt.text
    # Sortie de carburant : exige l'affectation ACTIVE du couple véhicule/conducteur (rotation pesée).
    active = next(
        item
        for item in client.get(f"{API}/vehicle-assignments", headers=ops.headers).json()["items"]
        if item["status"] == "ACTIVE"
    )
    # Le relevé exigé dépend de la catégorie du véhicule (compteur kilométrique ou horaire).
    for meter_kind in ("ODOMETER", "HOUR_METER"):
        issue = client.post(
            f"{API}/fuel/issues",
            headers=ops.headers,
            json={
                "fuel_tank_id": fuel_tank,
                "vehicle_id": active["vehicle_id"],
                "driver_id": active["driver_id"],
                "meter_kind": meter_kind,
                "meter_value": "1000.0",
                "liters": "20.000",
                "requested_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
            },
        )
        if issue.status_code != 422:
            break
    assert issue.status_code == 201, issue.text
    return {
        "subcontractor_id": uuid.UUID(subcontractor.json()["subcontractor_id"]),
        "site_geofence_id": uuid.UUID(geofence.json()["site_geofence_id"]),
        "fuel_supplier_id": uuid.UUID(supplier.json()["fuel_supplier_id"]),
        "fuel_purchase_order_id": uuid.UUID(purchase.json()["fuel_purchase_order_id"]),
        "fuel_issue_id": uuid.UUID(issue.json()["fuel_issue_id"]),
    }


def _weighed_rotation(  # type: ignore[no-untyped-def]
    client: TestClient, a: TenantFixture, hr, ops: Persona, category: str, places: list[str], material: str
) -> uuid.UUID:
    """Lot 2b : affectation active, mission chargée et pesée en saisie dégradée (approbation testable)."""
    vehicle = client.post(
        f"{API}/vehicles",
        headers=a.admin.headers,
        json={"site_id": str(a.sites["S1"]), "vehicle_category_id": category, "fleet_number": "PARC-002"},
    ).json()["vehicle_id"]
    driver = client.post(
        f"{API}/drivers",
        headers=hr.headers,
        json={
            "site_id": str(a.sites["S1"]),
            "employee_number": "MAT-002",
            "last_name": "Nom-Test",
            "first_name": "B",
        },
    ).json()["driver_id"]
    client.post(
        f"{API}/drivers/{driver}/licenses",
        headers=hr.headers,
        json={
            **SAMPLE_BODIES[("POST", "/drivers/{driver_id}/licenses")],
            "license_number": "PERMIS-FICTIF-9998",
        },
    )
    client.post(
        f"{API}/drivers/{driver}/qualifications",
        headers=hr.headers,
        json={
            "qualification_type": "DRIVING_AUTHORIZATION",
            "vehicle_category_id": category,
            "valid_from": "2024-01-01",
        },
    )
    assignment = client.post(
        f"{API}/vehicle-assignments",
        headers=ops.headers,
        json={"vehicle_id": vehicle, "driver_id": driver, "valid_from": datetime.now(UTC).isoformat()},
    )
    assert assignment.status_code == 201, assignment.text
    mission = client.post(
        f"{API}/missions",
        headers=ops.headers,
        json={
            "vehicle_assignment_id": assignment.json()["vehicle_assignment_id"],
            "origin_location_id": places[0],
            "destination_location_id": places[1],
            "material_id": material,
            "planned_start": datetime.now(UTC).isoformat(),
        },
    ).json()
    url = f"{API}/missions/{mission['mission_id']}"
    for event in ("DEPARTED", "ARRIVED_LOADING", "LOADED"):
        version = client.get(url, headers=ops.headers).headers["ETag"]
        done = client.post(
            f"{url}/events", headers={**ops.headers, "If-Match": version}, json={"event_type": event}
        )
        assert done.status_code == 200, done.text
    rotation = client.get(url, headers=ops.headers).json()["rotations"][0]["rotation_id"]
    bridge = client.post(
        f"{API}/site-locations",
        headers=a.admin.headers,
        json={"site_id": str(a.sites["S1"]), "code": "PONT-1", "name": "Pont 1", "kind": "WEIGHBRIDGE"},
    ).json()["site_location_id"]
    ticket = client.post(
        f"{API}/weighing-tickets",
        headers=ops.headers,
        json={
            "rotation_id": rotation,
            "weighbridge_location_id": bridge,
            "ticket_number": "T-0001",
            "source": "MANUAL_DEGRADED",
            "degraded_reason": "WEIGHBRIDGE_DOWN",
            "weighed_at": datetime.now(UTC).isoformat(),
            "gross_kg": 50000,
            "tare_kg": 20000,
        },
    )
    assert ticket.status_code == 201, ticket.text
    return uuid.UUID(ticket.json()["weighing_ticket_id"])


def _routes() -> list[tuple[str, str, str]]:
    return [
        (perm.name, route.method, route.path)
        for perm in MATRIX.permissions.values()
        if perm.tranche != "later"
        for route in perm.routes
    ]


def _mining_world(
    client: TestClient, a: TenantFixture, ops: Persona, hse: Persona
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    """Boucle readiness pour le tour RBAC : révision propre (zéro anomalie), qualification
    approuvée quatre-yeux, rapport enregistré — cibles des routes readiness (Phase 6).

    Réutilise les personas du monde (aucun utilisateur créé : le plan SaaS du module
    plafonne le quota) ; leurs identifiants viennent de /me."""
    site = a.sites["S1"]
    ops_id = uuid.UUID(client.get(f"{API}/me", headers=ops.headers).json()["user_account_id"])
    hse_id = uuid.UUID(client.get(f"{API}/me", headers=hse.headers).json()["user_account_id"])
    revision = uuid.uuid4()
    with new_session() as db:
        set_tenant_context(db, a.tenant_id)
        params = {"t": a.tenant_id, "s": site, "r": revision}
        db.execute(
            text(
                "INSERT INTO mining_route_revision (tenant_id, site_id, revision_id, version, provenance) "
                "VALUES (:t, :s, :r, 1, 'Synthetic survey')"
            ),
            params,
        )
        for key, longitude in (("a", -13.5), ("b", -13.499)):
            params[key] = uuid.uuid4()
            db.execute(
                text(
                    "INSERT INTO mining_route_node (tenant_id, site_id, revision_id, node_id, "
                    "position, provenance) VALUES (:t, :s, :r, :node, "
                    "ST_SetSRID(ST_Point(:lon, 9.5), 4326), 'Synthetic survey')"
                ),
                {**params, "node": params[key], "lon": longitude},
            )
        params["segment"] = uuid.uuid4()
        db.execute(
            text(
                "INSERT INTO mining_route_segment (tenant_id, site_id, revision_id, segment_id, "
                "origin_id, destination_id, path, distance_m, duration_seconds, provenance) "
                "SELECT :t, :s, :r, :segment, x.node_id, y.node_id, ST_MakeLine(x.position, y.position), "
                "110, 20, 'Synthetic survey' FROM mining_route_node x, mining_route_node y "
                "WHERE x.node_id = :a AND y.node_id = :b"
            ),
            params,
        )
        db.execute(
            text(
                "INSERT INTO mining_road_restriction (tenant_id, site_id, revision_id, segment_id, "
                "max_gross_mass_kg, max_speed_kmh, max_height_mm, max_width_mm, max_length_mm, "
                "uphill_permille, downhill_permille, provenance) "
                "VALUES (:t, :s, :r, :segment, 40000, 30, 4500, 3500, 13000, 80, 60, 'Synthetic survey')"
            ),
            params,
        )
        category = db.execute(
            text(
                "SELECT vehicle_category_id FROM vehicle_category WHERE tenant_id = :t AND is_active "
                "ORDER BY vehicle_category_id LIMIT 1"
            ),
            params,
        ).scalar_one()
        db.execute(
            text(
                "INSERT INTO mining_road_allowed_category (tenant_id, site_id, revision_id, segment_id, "
                "vehicle_category_id) VALUES (:t, :s, :r, :segment, :category)"
            ),
            {**params, "category": category},
        )

        def mining_principal(user_id: uuid.UUID, role: str) -> Authorized:
            built = Principal(user_id, a.tenant_id, "CUSTOMER", uuid.uuid4(), (Grant(role, "SITE", site),))
            return Authorized(built, evaluate(built, "dispatch.readiness.record"), db, SystemClock())

        qualification = propose_tolerance_qualification(
            mining_principal(ops_id, "OPS_MANAGER"),
            site_id=site,
            tolerance_m=2.0,
            survey_source="Topographic campaign RBAC",
            measurement_method="GNSS RTK",
            instrument_precision_m=0.05,
            surveyed_on=date.today() - timedelta(days=1),
            referential_version="topo-ref-v3",
            justification="Levé périmétrique du réseau d'haulage",
            responsible_user_id=ops_id,
        )
        approve_tolerance_qualification(
            mining_principal(hse_id, "HSE"), site_id=site, qualification_id=qualification
        )
        report = record_draft_readiness(
            mining_principal(ops_id, "OPS_MANAGER"),
            site_id=site,
            revision_id=revision,
            tolerance_m=2.0,
            tolerance_qualification_id=qualification,
        )
        db.commit()
    return revision, report.report_id, qualification


# P10-A : un même nom de paramètre désigne des entités distinctes selon la route ; sans alias, la
# route recevait l'identifiant d'une autre entité (inexistant pour elle) et son test était vacant.
ROUTE_OBJECT_ALIASES: dict[str, dict[str, str]] = {
    "/preventive-plans/{plan_id}/suspend": {"plan_id": "preventive_plan_id"},
    "/preventive-plans/{plan_id}/revise": {"plan_id": "preventive_plan_id"},
    "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/retire": {
        "qualification_id": "tolerance_qualification_id"
    },
    "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/approve": {
        "qualification_id": "tolerance_qualification_id"
    },
    "/iot/gateways/{gateway_id}/credentials": {"gateway_id": "physical_gateway_id"},
    "/iot/gateways/{gateway_id}/credentials/{credential_id}/revoke": {"gateway_id": "physical_gateway_id"},
}


def _route_ids(path: str, ids: dict[str, uuid.UUID]) -> dict[str, uuid.UUID]:
    aliases = ROUTE_OBJECT_ALIASES.get(path, {})
    resolved = dict(ids)
    for param, key in aliases.items():
        resolved.pop(param, None)
        if key in ids:
            resolved[param] = ids[key]
    return resolved


def _call(client: TestClient, method: str, path: str, headers: dict[str, str], ids: dict[str, uuid.UUID]):  # type: ignore[no-untyped-def]
    ids = _route_ids(path, ids)
    url = API + PARAM.sub(lambda m: str(ids.get(m.group(1), uuid.uuid4())), path)
    body = SAMPLE_BODIES.get((method, path))
    query = {
        k: PARAM.sub(lambda m: str(ids.get(m.group(1), uuid.uuid4())), v)
        for k, v in SAMPLE_QUERIES.get((method, path), {}).items()
    }
    return client.request(
        method, url, headers={**headers, "If-Match": '"1"'}, json=body, params=query or None
    )


# --- ST-01 --------------------------------------------------------------------------------------------


def test_st01_every_route_declares_exactly_the_matrix_permission(client: TestClient) -> None:
    """Inventaire via le schéma OpenAPI (indépendant des structures internes du routeur FastAPI).

    `x-permission` est dérivé de la dépendance `Require` réellement attachée à la route (SecuredRoute).
    """
    declared = MATRIX.route_permissions()
    schema = client.get(f"{API}/openapi.json").json()
    seen: set[tuple[str, str]] = set()
    problems = []
    for full_path, operations in schema["paths"].items():
        path = full_path.removeprefix(API)
        for method, operation in operations.items():
            key = (method.upper(), path)
            seen.add(key)
            permission = operation.get("x-permission")
            if key in MATRIX.public_routes:
                if permission is not None:
                    problems.append(f"{key} est publique mais exige {permission}")
            elif declared.get(key) != permission:
                problems.append(f"{key}: code={permission} matrice={declared.get(key)}")
    missing = (set(declared) | set(MATRIX.public_routes)) - seen
    assert problems == [] and missing == set()


def test_st01_openapi_exposes_x_permission(client: TestClient) -> None:
    schema = client.get(f"{API}/openapi.json").json()
    for (method, path), permission in MATRIX.route_permissions().items():
        assert schema["paths"][API + path][method.lower()]["x-permission"] == permission


# --- ST-02 (refus) ------------------------------------------------------------------------------------


def _denied_cases() -> list[tuple[str, str, str, str, str]]:
    personas = [("PLATFORM_ADMIN", "PLATFORM")] + [
        (code, scope)
        for code, role in MATRIX.roles.items()
        if role.tenant_kind == "CUSTOMER"
        for scope in role.allowed_scopes
    ]
    return [
        (permission, method, path, role, scope)
        for permission, method, path in _routes()
        for role, scope in personas
        if scope not in MATRIX.permissions[permission].grants.get(role, ())
    ]


@pytest.mark.parametrize(("permission", "method", "path", "role", "scope"), _denied_cases())
def test_st02_role_without_permission_gets_403(
    client: TestClient, world: World, permission: str, method: str, path: str, role: str, scope: str
) -> None:
    persona = next(p for p in world.personas if p.role == role and p.scope == scope)
    resp = _call(client, method, path, persona.headers, world.a_objects)
    assert resp.status_code == 403, (persona.label, resp.text)
    assert resp.json()["code"] == "PERMISSION_DENIED"


def test_st02_denials_are_audited(client: TestClient, world: World) -> None:
    hr = next(p for p in world.personas if p.role == "HR" and p.scope == "TENANT")
    client.get(f"{API}/audit-events", headers=hr.headers)
    events = client.get(
        f"{API}/audit-events", headers=world.a.admin.headers, params={"action": "audit.event.read"}
    ).json()["items"]
    assert any(e["outcome"] == "DENIED" and e["reason"] == "PERMISSION_DENIED" for e in events)


# --- ST-02 (accès autorisés en lecture) ---------------------------------------------------------------


def _allowed_reads() -> list[tuple[str, str, str, str]]:
    cases = []
    for permission, method, path in _routes():
        if method != "GET":
            continue
        for role, scopes in MATRIX.permissions[permission].grants.items():
            cases.extend((path, permission, role, scope) for scope in scopes)
    return cases


@pytest.mark.parametrize(("path", "permission", "role", "scope"), _allowed_reads())
def test_st02_granted_reads_succeed_within_scope(
    client: TestClient,
    world: World,
    path: str,
    permission: str,
    role: str,
    scope: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    persona = next(p for p in world.personas if p.role == role and p.scope == scope)
    if path == "/legal-contracts/storage-reconciliation":
        # S3 is intentionally disabled in the CI test environment; preserve the real RBAC gate.
        monkeypatch.setattr(
            legal_router,
            "build_private_contract_store",
            lambda _settings: SimpleNamespace(client=object(), bucket="test-private"),
        )
        monkeypatch.setattr(
            legal_router,
            "summarize_tenant_contract_storage",
            lambda **_kwargs: SimpleNamespace(orphan_count=0, missing_count=0, consistent=True),
        )
    resp = _call(client, "GET", path, persona.headers, world.a_objects)
    assert resp.status_code == 200, (persona.label, permission, resp.text)


def test_site_scoped_role_sees_only_its_site(client: TestClient, world: World) -> None:
    dispatcher = next(p for p in world.personas if p.role == "DISPATCHER")
    listed = client.get(f"{API}/sites", headers=dispatcher.headers).json()
    assert [s["site_id"] for s in listed["items"]] == [str(world.a.sites["S1"])] and listed["total"] == 1
    other = client.get(f"{API}/sites/{world.a.sites['S2']}", headers=dispatcher.headers)
    assert other.status_code == 404 and other.json()["code"] == "NOT_FOUND"


# --- Isolation inter-tenant ---------------------------------------------------------------------------


def _item_routes() -> list[tuple[str, str, str, str]]:
    cases = []
    for permission, method, path in _routes():
        if "{" not in path or path.startswith("/platform"):
            continue
        for role in ("TENANT_ADMIN", "AUDITOR", "HR", "OPS_MANAGER", *EXTRA_FOREIGN_ROLES):
            if "TENANT" in MATRIX.permissions[permission].grants.get(role, ()):
                cases.append((permission, method, path, role))
                break
    return cases


def _strip(body: dict) -> dict:  # type: ignore[type-arg]
    return {k: v for k, v in body.items() if k != "request_id"}


@pytest.mark.parametrize(("permission", "method", "path", "role"), _item_routes())
def test_isolation_foreign_object_is_indistinguishable_from_missing(
    client: TestClient, world: World, permission: str, method: str, path: str, role: str
) -> None:
    persona = world.b_personas[role]
    before = client.get(f"{API}/audit-events", headers=world.a.admin.headers).json()["total"]
    foreign = _call(client, method, path, persona.headers, world.a_objects)
    missing = _call(client, method, path, persona.headers, {})
    assert foreign.status_code == missing.status_code == 404, (permission, foreign.text)
    assert _strip(foreign.json()) == _strip(missing.json())
    assert client.get(f"{API}/audit-events", headers=world.a.admin.headers).json()["total"] == before


def test_isolation_lists_never_include_other_tenant(client: TestClient, world: World) -> None:
    b_admin = world.b.admin.headers
    sites = client.get(f"{API}/sites", headers=b_admin).json()
    users = client.get(f"{API}/users", headers=b_admin).json()
    events = client.get(f"{API}/audit-events", headers=b_admin).json()
    assert {s["site_id"] for s in sites["items"]}.isdisjoint({str(x) for x in world.a.sites.values()})
    assert str(world.a_objects["user_id"]) not in {u["user_account_id"] for u in users["items"]}
    assert str(world.a_objects["event_id"]) not in {e["audit_event_id"] for e in events["items"]}


def test_isolation_foreign_reference_in_body_is_422(client: TestClient, world: World) -> None:
    resp = client.post(
        f"{API}/users",
        headers=world.b.admin.headers,
        json={
            "email": f"x.{uuid.uuid4().hex[:6]}@example.com",
            "display_name": "Nom-Test X",
            "role_code": "DISPATCHER",
            "scope_type": "SITE",
            "site_id": str(world.a.sites["S1"]),
        },
    )
    assert resp.status_code == 422 and resp.json()["code"] == "REFERENCE_NOT_FOUND"


def test_isolation_tenant_id_in_body_is_rejected(client: TestClient, world: World) -> None:
    resp = client.post(
        f"{API}/sites",
        headers=world.b.admin.headers,
        json={"code": "ZZ", "name": "Site intrus", "site_type": "MINE", "tenant_id": str(world.a.tenant_id)},
    )
    assert resp.status_code == 422 and resp.json()["code"] == "VALIDATION_ERROR"


# --- P10-A : balayage IDOR (site, corps de requête, listes) ------------------------------------------
#
# Oracle (MATRICE_RBAC §1.1.6 et §7.2) : une attribution SITE sur S2 qui porte la permission,
# appliquée à un objet de S1 → 404 indiscernable d'un UUID inexistant, sans effet de bord ; une
# référence étrangère (autre tenant, ou autre site pour un rôle SITE) dans le corps → refus
# (404 / 422 REFERENCE_NOT_FOUND), rien n'est créé.

# Clés de `World.a_objects` (statiques : la paramétrisation est calculée à la collecte).
WORLD_OBJECT_KEYS = frozenset(
    {
        "physical_gateway_id",
        "credential_id",
        "sensor_id",
        "binding_id",
        "subscription_id",
        "invoice_id",
        "template_id",
        "hse_inspection_id",
        "hse_evidence_id",
        "tyre_id",
        "hse_incident_id",
        "hse_corrective_action_id",
        "work_order_id",
        "vehicle_document_id",
        "weighing_ticket_id",
        "site_location_id",
        "material_id",
        "mission_id",
        "vehicle_assignment_id",
        "vehicle_id",
        "category_id",
        "driver_id",
        "license_id",
        "qualification_id",
        "site_id",
        "user_id",
        "assignment_id",
        "event_id",
        "tenant_id",
        "fuel_tank_id",
        "fuel_pump_id",
        "fuel_pump_anomaly_case_id",
        "data_quality_anomaly_id",
        "plan_id",
        "contract_id",
        "revision_id",
        "report_id",
        "preventive_plan_id",
        "declaration_id",
        "due_id",
        "tolerance_qualification_id",
        "gateway_id",
        "manufacturer_id",
        "subcontractor_id",
        "site_geofence_id",
        "fuel_supplier_id",
        "fuel_purchase_order_id",
        "fuel_issue_id",
    }
)

# Objets de la société A rattachés au site S1 (les autres sont de portée tenant ou plateforme).
S1_OBJECT_KEYS = WORLD_OBJECT_KEYS - {
    "subscription_id",
    "invoice_id",
    "template_id",
    "material_id",
    "category_id",
    "user_id",
    "assignment_id",
    "event_id",
    "tenant_id",
    "plan_id",
    "manufacturer_id",
    "subcontractor_id",
}

# Routes « item » sans objet réel dans le monde de test, avec la justification et la preuve
# d'isolation existante ailleurs. Une nouvelle route « item » non couverte fait échouer
# `test_p10a_item_route_inventory_has_no_silent_gap` : il faut lui créer un objet ou la justifier ici.
UNCOVERED_ITEM_ROUTES: dict[tuple[str, str], str] = {
    ("POST", "/legal-contracts/{contract_id}/documents/{document_id}/verify"): (
        "justificatif stocké en objet privé + antivirus : tests/test_legal_contract_review.py"
    ),
    ("POST", "/fuel/alerts/{fuel_stock_alert_id}/acknowledge"): (
        "alerte produite par le moteur de seuils : tests/test_fuel_pumps.py, test_fuel_dashboard.py"
    ),
    ("POST", "/gps/alerts/{gps_alert_id}/acknowledge"): (
        "alerte produite par l'ingestion GPS : tests/test_gps_alerts.py (autre tenant, autre site)"
    ),
    ("POST", "/sites/{site_id}/mining/vehicles/{vehicle_id}/profiles/{profile_id}/approve"): (
        "profil minier : tests/test_mining_profile_approval.py"
    ),
    ("POST", "/vehicles/{vehicle_id}/gps/quarantine/{quarantine_id}/discard"): (
        "quarantaine produite par l'ingestion GPS : tests/test_gps_future_quarantine.py"
    ),
    ("POST", "/part-replenishments/{replenishment_id}/submit"): "tests/test_replenishment_drafts.py",
    ("POST", "/part-replenishments/{replenishment_id}/decision"): "tests/test_replenishment_drafts.py",
    ("POST", "/part-reservations/{reservation_id}/consume"): "tests/test_parts_reservations.py",
    ("POST", "/part-reservations/{reservation_id}/release"): "tests/test_parts_reservations.py",
    ("POST", "/me/sessions/{session_id}/revoke"): "objet du compte courant : tests/test_sessions.py",
    ("POST", "/me/gps/shares/{share_id}/positions"): "partage du compte courant : test_live_location_api.py",
    (
        "POST",
        "/me/gps/shares/{share_id}/deferred-positions",
    ): "partage du compte courant : test_gps_deferred_api.py",
    ("POST", "/me/gps/shares/{share_id}/stop"): "partage du compte courant : test_live_location_api.py",
}


def _resolvable(path: str) -> bool:
    keys = {**{k: k for k in WORLD_OBJECT_KEYS}}
    for param, key in ROUTE_OBJECT_ALIASES.get(path, {}).items():
        keys[param] = key if key in WORLD_OBJECT_KEYS else ""
    return all(keys.get(name) for name in PARAM.findall(path))


def test_p10a_item_route_inventory_has_no_silent_gap(world: World) -> None:
    """Toute route « item » reçoit un objet réel, ou figure dans la liste justifiée ci-dessus."""
    assert set(world.a_objects) == WORLD_OBJECT_KEYS
    unresolved = {
        (method, path)
        for _, method, path in _routes()
        if "{" in path and not path.startswith("/platform") and not _resolvable(path)
    }
    assert unresolved == set(UNCOVERED_ITEM_ROUTES)


def _site_item_cases() -> list[tuple[str, str, str, str]]:
    cases = []
    for permission, method, path in _routes():
        spec = MATRIX.permissions[permission]
        if not spec.site_bound or "{" not in path or path.startswith(("/platform", "/me/")):
            continue
        if not _resolvable(path):
            continue
        for role, scopes in sorted(spec.grants.items()):
            if "SITE" in scopes:
                cases.append((permission, method, path, role))
    return cases


@pytest.mark.parametrize(("permission", "method", "path", "role"), _site_item_cases())
def test_p10a_other_site_object_is_indistinguishable_from_missing(
    client: TestClient, world: World, permission: str, method: str, path: str, role: str
) -> None:
    """Étape 3 (MATRICE_RBAC §1.1.6 b) : rôle SITE sur S2, objet de S1 → 404 sans effet de bord."""
    persona = world.s2_personas[role]
    before = client.get(f"{API}/audit-events", headers=world.a.admin.headers).json()["total"]
    foreign = _call(client, method, path, persona.headers, world.a_objects)
    missing = _call(client, method, path, persona.headers, {})
    assert foreign.status_code == missing.status_code == 404, (permission, role, foreign.text)
    assert _strip(foreign.json()) == _strip(missing.json())
    assert client.get(f"{API}/audit-events", headers=world.a.admin.headers).json()["total"] == before


def _collection_reads() -> list[tuple[str, str]]:
    return [
        (permission, path)
        for permission, method, path in _routes()
        if method == "GET" and "{" not in path and not path.startswith(("/platform", "/me"))
    ]


def _leaks(body: str, objects: dict[str, uuid.UUID], keys: frozenset[str]) -> list[str]:
    return sorted(key for key in keys if str(objects[key]) in body)


@pytest.mark.parametrize(("permission", "path"), _collection_reads())
def test_p10a_collections_never_expose_other_tenant_objects(
    client: TestClient, world: World, permission: str, path: str
) -> None:
    """Listes et tableaux de bord : aucun identifiant d'un objet de la société A chez B."""
    grants = MATRIX.permissions[permission].grants
    persona = next((p for code, p in world.b_personas.items() if "TENANT" in grants.get(code, ())), None)
    if persona is None:
        pytest.skip("aucun rôle tenant de la société B ne porte cette permission")
    query = {
        k: PARAM.sub(lambda m: str(world.b.sites["S1"]) if m.group(1) == "site_id" else str(uuid.uuid4()), v)
        for k, v in SAMPLE_QUERIES.get(("GET", path), {}).items()
    }
    resp = client.get(f"{API}{path}", headers=persona.headers, params=query or None)
    # 503 : rapprochement du stockage objet, désactivé dans l'environnement de test (aucune donnée).
    assert resp.status_code in (200, 404, 422, 503), (permission, resp.text)
    assert _leaks(resp.text, world.a_objects, WORLD_OBJECT_KEYS - {"plan_id"}) == [], permission


def _site_collection_cases() -> list[tuple[str, str, str]]:
    return [
        (permission, path, role)
        for permission, path in _collection_reads()
        if MATRIX.permissions[permission].site_bound
        for role, scopes in sorted(MATRIX.permissions[permission].grants.items())
        if "SITE" in scopes
    ]


@pytest.mark.parametrize(("permission", "path", "role"), _site_collection_cases())
def test_p10a_site_scoped_collections_never_expose_other_site_objects(
    client: TestClient, world: World, permission: str, path: str, role: str
) -> None:
    """MATRICE_RBAC §1.1.6 c : collection filtrée par portée — aucun objet de S1 pour un rôle S2."""
    persona = world.s2_personas[role]
    query = {
        k: PARAM.sub(lambda m: str(world.a.sites["S2"]) if m.group(1) == "site_id" else str(uuid.uuid4()), v)
        for k, v in SAMPLE_QUERIES.get(("GET", path), {}).items()
    }
    resp = client.get(f"{API}{path}", headers=persona.headers, params=query or None)
    assert resp.status_code in (200, 404, 422), (permission, role, resp.text)
    assert _leaks(resp.text, world.a_objects, S1_OBJECT_KEYS) == [], (permission, role)


def _future(days: int) -> str:
    return (datetime.now(UTC) + timedelta(days=days)).isoformat()


def _past(hours: int) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


# Corps valides référençant des objets de la société A / du site S1 (identifiants dans le corps).
FOREIGN_BODY_CASES: dict[str, object] = {
    "/vehicles": lambda o, u: {
        "site_id": str(o["site_id"]),
        "vehicle_category_id": str(o["category_id"]),
        "fleet_number": f"P10A-{u}",
    },
    "/drivers": lambda o, u: {
        "site_id": str(o["site_id"]),
        "employee_number": f"MAT-{u}",
        "last_name": "Nom-Test",
        "first_name": "P",
    },
    "/vehicle-assignments": lambda o, u: {
        "vehicle_id": str(o["vehicle_id"]),
        "driver_id": str(o["driver_id"]),
        "valid_from": _future(400),
    },
    "/site-locations": lambda o, u: {
        "site_id": str(o["site_id"]),
        "code": f"L-{u}",
        "name": "Lieu fictif",
        "kind": "LOADING_POINT",
    },
    "/missions": lambda o, u: {
        "vehicle_assignment_id": str(o["vehicle_assignment_id"]),
        "origin_location_id": str(o["site_location_id"]),
        "destination_location_id": str(o["site_location_id"]),
        "material_id": str(o["material_id"]),
        "planned_start": _future(8),
    },
    "/work-orders": lambda o, u: {"vehicle_id": str(o["vehicle_id"]), "symptom_code": "ENGINE"},
    "/preventive-plans": lambda o, u: {
        "vehicle_id": str(o["vehicle_id"]),
        "code": f"P-{u}",
        "days_interval": 30,
    },
    "/preventive-declarations": lambda o, u: {
        "vehicle_id": str(o["vehicle_id"]),
        "plan_code": "RBAC-PREV",
        "knowledge": "KNOWN",
        "serviced_at": _past(2),
    },
    "/preventive-dues/evaluate": lambda o, u: {"site_id": str(o["site_id"])},
    "/tyres": lambda o, u: {
        "site_id": str(o["site_id"]),
        "serial_number": f"SN-{u}",
        "brand": "MarqueFictive",
        "model": "Minier",
        "size": "27.00R49",
        "category": "DRIVE",
        "initial_tread_mm": "80.0",
        "scrap_tread_mm": "10.0",
    },
    "/iot/gateways": lambda o, u: {
        "site_id": str(o["site_id"]),
        "manufacturer_id": str(o["manufacturer_id"]),
        "external_id": f"G-{u}",
        "model": "Demo",
        "source_kind": "SIMULATED",
    },
    "/iot/sensors": lambda o, u: {
        "gateway_id": str(o["gateway_id"]),
        "manufacturer_id": str(o["manufacturer_id"]),
        "external_id": f"S-{u}",
        "model": "Demo",
        "sensor_kind": "TPMS",
    },
    "/costs/budgets": lambda o, u: {
        "site_id": str(o["site_id"]),
        "month": "2031-01",
        "component": "FUEL",
        "amount": "1000.00",
        "currency": "GNF",
    },
    "/legal-contracts": lambda o, u: {
        "site_id": str(o["site_id"]),
        "reference": f"CTR-{u}",
        "title": "Contrat fictif",
        "contract_type": "SUPPLIER",
        "counterparty_name": "Contrepartie fictive",
    },
    "/insurance-policies": lambda o, u: {
        "site_id": str(o["site_id"]),
        "policy_number": f"POL-{u}",
        "insurer_name": "Assureur fictif",
        "coverage_type": "FLEET",
        "coverage_start": "2031-01-01",
        "coverage_end": "2031-12-31",
        "contract_id": str(o["contract_id"]),
    },
    "/fuel/tanks": lambda o, u: {
        "site_id": str(o["site_id"]),
        "code": f"CUVE-{u}",
        "fuel_type": "DIESEL",
        "capacity_liters": 10000,
    },
    "/fuel/pumps": lambda o, u: {
        "fuel_tank_id": str(o["fuel_tank_id"]),
        "code": f"POMPE-{u}",
        "name": "Pompe",
    },
    "/fuel/suppliers": lambda o, u: {"site_id": str(o["site_id"]), "code": f"F-{u}", "name": "Fournisseur"},
    "/fuel/purchases": lambda o, u: {
        "fuel_supplier_id": str(o["fuel_supplier_id"]),
        "fuel_tank_id": str(o["fuel_tank_id"]),
        "reference": f"BC-{u}",
        "quantity_liters": "100.000",
        "unit_price": "12000.00",
        "currency": "GNF",
        "ordered_at": _past(3),
    },
    "/fuel/issues": lambda o, u: {
        "fuel_tank_id": str(o["fuel_tank_id"]),
        "vehicle_id": str(o["vehicle_id"]),
        "driver_id": str(o["driver_id"]),
        "liters": "10.000",
        "requested_at": _past(1),
    },
    "/hse/incidents": lambda o, u: {
        "site_id": str(o["site_id"]),
        "category": "NEAR_MISS",
        "severity": "LOW",
        "title": "Fictif",
        "description": "Description fictive de l'événement.",
        "occurred_at": _past(1),
        "vehicle_id": str(o["vehicle_id"]),
    },
    "/hse/inspections": lambda o, u: {
        "site_id": str(o["site_id"]),
        "hse_checklist_template_id": str(o["template_id"]),
        "performed_at": _past(1),
        "answers": [{"item_key": "epi", "result": "COMPLIANT"}],
    },
    "/geofences": lambda o, u: {
        "site_id": str(o["site_id"]),
        "code": f"Z-{u}",
        "name": "Zone",
        "kind": "LOADING_AREA",
        "coordinates": [(-13.710, 9.500), (-13.700, 9.500), (-13.700, 9.510), (-13.710, 9.510)],
    },
    "/role-assignments": lambda o, u: {
        "user_account_id": str(o["user_id"]),
        "role_code": "AUDITOR",
        "scope_type": "TENANT",
    },
}

_REFUSALS = {(404, "NOT_FOUND"), (422, "REFERENCE_NOT_FOUND")}


def _foreign_body_cases() -> list[tuple[str, str, str]]:
    cases = []
    for path in sorted(FOREIGN_BODY_CASES):
        spec = MATRIX.permissions[MATRIX.route_permissions()[("POST", path)]]
        foreign_roles = ("TENANT_ADMIN", "AUDITOR", "HR", "OPS_MANAGER", *EXTRA_FOREIGN_ROLES)
        tenant_role = next((r for r in foreign_roles if "TENANT" in spec.grants.get(r, ())), None)
        if tenant_role:
            cases.append((path, "other_tenant", tenant_role))
        site_roles = [r for r, scopes in sorted(spec.grants.items()) if "SITE" in scopes]
        if spec.site_bound and site_roles:
            cases.append(
                (path, "other_site", "OPS_MANAGER" if "OPS_MANAGER" in site_roles else site_roles[0])
            )
    return cases


def _audit_total(client: TestClient, headers: dict[str, str]) -> int:
    total: int = client.get(f"{API}/audit-events", headers=headers).json()["total"]
    return total


@pytest.mark.parametrize(("path", "who", "role"), _foreign_body_cases())
def test_p10a_foreign_reference_in_body_is_refused_without_side_effect(
    client: TestClient, world: World, path: str, who: str, role: str
) -> None:
    """IDOR par le corps : identifiants d'un autre tenant, ou d'un site non habilité → refus, rien créé."""
    persona = world.b_personas[role] if who == "other_tenant" else world.s2_personas[role]
    if path.startswith("/iot/") and who == "other_tenant":
        # Sans droit IoT, B serait refusé (403) avant l'examen des références : cas vacant.
        assert change_iot_entitlement(world.b.tenant_id, True, "P10-A isolation IoT", True) == 0
    body = FOREIGN_BODY_CASES[path](world.a_objects, uuid.uuid4().hex[:6])  # type: ignore[operator]
    a_before = _audit_total(client, world.a.admin.headers)
    b_before = _audit_total(client, world.b.admin.headers)
    resp = client.post(f"{API}{path}", headers=persona.headers, json=body)
    assert (resp.status_code, resp.json().get("code")) in _REFUSALS, (who, role, resp.text)
    assert _audit_total(client, world.a.admin.headers) == a_before
    assert _audit_total(client, world.b.admin.headers) == b_before
