"""Human decisions on a physical wheel review stay append-only and scoped."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.cli import change_iot_entitlement
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot.models import IoTWheelMeasurement
from app.iot.review_storage import persist_review_events
from app.iot.wheel_review_rules import ReviewLimits
from tests.conftest import API, Account, Api, TenantFixture


@dataclass
class Observation:
    tenant: TenantFixture
    other: TenantFixture
    admin: Account
    local: Account
    remote: Account
    driver: Account
    mechanic: Account
    sensor_id: UUID
    measurement_id: UUID


def _observation(client: TestClient, api: Api) -> Observation:
    tenant = api.tenant()
    other = api.tenant()
    assert change_iot_entitlement(tenant.tenant_id, True, "Review decision", True) == 0
    assert change_iot_entitlement(other.tenant_id, True, "Review decision isolation", True) == 0
    admin = tenant.admin
    local = api.user(tenant, "OPS_MANAGER", "SITE", "S1")
    made = client.post(f"{API}/iot/manufacturers", headers=admin.headers, json={"name": "Decision OEM"})
    assert made.status_code == 201, made.text
    manufacturer_id = made.json()["manufacturer_id"]
    gateway = client.post(
        f"{API}/iot/gateways",
        headers=local.headers,
        json={
            "site_id": str(tenant.sites["S1"]),
            "manufacturer_id": manufacturer_id,
            "external_id": "DG1",
            "model": "Decision",
            "source_kind": "PHYSICAL",
        },
    )
    assert gateway.status_code == 201, gateway.text
    sensor = client.post(
        f"{API}/iot/sensors",
        headers=local.headers,
        json={
            "gateway_id": gateway.json()["gateway_id"],
            "manufacturer_id": manufacturer_id,
            "external_id": "DS1",
            "model": "Decision",
            "sensor_kind": "TPMS",
        },
    )
    assert sensor.status_code == 201, sensor.text
    sensor_id = UUID(sensor.json()["sensor_id"])
    measured = datetime(2026, 12, 9, tzinfo=UTC)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        measurement = IoTWheelMeasurement(
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            sensor_id=sensor_id,
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            external_event_id="review-decision",
            digest="c" * 64,
            measured_at=measured,
            received_at=measured,
            pressure_kpa=500,
        )
        db.add(measurement)
        db.flush()
        assert persist_review_events(
            db,
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            measurement_id=measurement.measurement_id,
            limits=ReviewLimits(600, 1000, 100),
            evaluated_at=measured,
            maximum_age=timedelta(minutes=5),
            future_tolerance=timedelta(seconds=5),
        ) == ("LOW_PRESSURE",)
        measurement_id = measurement.measurement_id
        db.commit()
    return Observation(
        tenant,
        other,
        admin,
        local,
        api.user(tenant, "OPS_MANAGER", "SITE", "S2"),
        api.user(tenant, "DRIVER", "SITE", "S1"),
        api.user(tenant, "MECHANIC", "SITE", "S1"),
        sensor_id,
        measurement_id,
    )


def _post(
    client: TestClient,
    headers: dict[str, str] | None,
    measurement_id: UUID,
    action: str,
    note: str,
    assignee: UUID | None = None,
    *,
    resolution_code: str | None = None,
    assignment_decision_id: str | None = None,
) -> Response:
    body: dict[str, str] = {
        "measurement_id": str(measurement_id),
        "review_code": "LOW_PRESSURE",
        "action": action,
        "note": note,
    }
    if assignee is not None:
        body["assignee_user_id"] = str(assignee)
    if resolution_code is not None:
        body["resolution_code"] = resolution_code
    if assignment_decision_id is not None:
        body["assignment_decision_id"] = assignment_decision_id
    return client.post(f"{API}/iot/review-decisions", headers=headers, json=body)


def test_review_decision_workflow_is_ordered_and_idempotent(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    local = world.local.headers
    measurement_id = world.measurement_id
    first = _post(client, local, measurement_id, "QUALIFIED", "Pression sous le seuil")
    assert first.status_code == 200, first.text
    created = first.json()
    assert created["action"] == "QUALIFIED"
    assert created["assignee_user_id"] is None
    replay = _post(client, local, measurement_id, "QUALIFIED", "Pression sous le seuil")
    assert replay.status_code == 200, replay.text
    assert replay.json()["decision_id"] == created["decision_id"]
    changed = _post(client, local, measurement_id, "QUALIFIED", "Autre motif")
    assert changed.status_code == 409 and changed.json()["code"] == "CONFLICT"
    skipped = _post(client, local, measurement_id, "ACKNOWLEDGED", "Trop tôt")
    assert skipped.status_code == 409 and skipped.json()["code"] == "CONFLICT"
    missing_assignee = _post(client, local, measurement_id, "ASSIGNED", "Sans personne")
    assert missing_assignee.status_code == 422
    foreign_assignee = _post(
        client, local, measurement_id, "ASSIGNED", "Hors société", world.other.admin.user_id
    )
    assert foreign_assignee.status_code == 404
    assert foreign_assignee.json()["code"] == "NOT_FOUND"
    assigned = _post(client, local, measurement_id, "ASSIGNED", "Atelier du matin", world.admin.user_id)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["assignee_user_id"] == str(world.admin.user_id)
    acknowledged = _post(
        client, world.admin.headers, measurement_id, "ACKNOWLEDGED", "Prise en compte atelier"
    )
    assert acknowledged.status_code == 200, acknowledged.text
    resolved = _post(
        client, local, measurement_id, "RESOLVED", "Pression rétablie", resolution_code="PRESSURE_CORRECTED"
    )
    assert resolved.status_code == 200, resolved.text
    period = {"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"}
    listed = client.get(f"{API}/iot/sensors/{world.sensor_id}/review-decisions", headers=local, params=period)
    assert listed.status_code == 200, listed.text
    assert [row["action"] for row in listed.json()] == [
        "QUALIFIED",
        "ASSIGNED",
        "ACKNOWLEDGED",
        "RESOLVED",
    ]
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        audits = db.scalar(
            text(
                "SELECT count(*) FROM audit_event WHERE tenant_id = :tenant "
                "AND action = 'iot.review.decide' AND outcome = 'SUCCESS'"
            ),
            {"tenant": world.tenant.tenant_id},
        )
        events = db.scalar(
            text("SELECT count(*) FROM iot_wheel_review_event WHERE tenant_id = :tenant"),
            {"tenant": world.tenant.tenant_id},
        )
    assert audits == 4
    assert events == 1


def test_review_decision_access_is_scoped(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    measurement_id = world.measurement_id
    period = {"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"}
    url = f"{API}/iot/sensors/{world.sensor_id}/review-decisions"
    local = world.local.headers
    anonymous = _post(client, None, measurement_id, "QUALIFIED", "Anonyme")
    assert anonymous.status_code == 401
    driver = _post(client, world.driver.headers, measurement_id, "QUALIFIED", "Conducteur")
    assert driver.status_code == 403
    mechanic = _post(client, world.mechanic.headers, measurement_id, "QUALIFIED", "Mécanicien")
    assert mechanic.status_code == 403
    remote = _post(client, world.remote.headers, measurement_id, "QUALIFIED", "Autre site")
    assert remote.status_code == 404
    other = _post(client, world.other.admin.headers, measurement_id, "QUALIFIED", "Autre société")
    assert other.status_code == 404
    unknown = _post(client, local, uuid4(), "QUALIFIED", "Inconnue")
    assert unknown.status_code == 404
    created = _post(client, local, measurement_id, "QUALIFIED", "Visible en lecture")
    assert created.status_code == 200, created.text
    assert client.get(url, headers=world.mechanic.headers, params=period).status_code == 200
    assert client.get(url, headers=world.remote.headers, params=period).status_code == 404
    assert client.get(url, headers=world.other.admin.headers, params=period).status_code == 404
    assert client.get(url, headers=local, params={**period, "limit": 501}).status_code == 422


def test_review_decision_row_cannot_be_updated(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    created = _post(client, world.local.headers, world.measurement_id, "QUALIFIED", "Historique figé")
    assert created.status_code == 200, created.text
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        try:
            db.execute(
                text("UPDATE iot_wheel_review_decision SET note = 'modifiée' WHERE decision_id = :id"),
                {"id": created.json()["decision_id"]},
            )
            raise AssertionError("la décision aurait dû rester immuable")
        except DBAPIError:
            db.rollback()


def test_review_assignee_must_hold_decision_right_on_review_site(client: TestClient, api: Api) -> None:
    """P01-A : un affectataire actif du tenant ne suffit pas, il doit pouvoir décider sur ce site."""
    world = _observation(client, api)
    local = world.local.headers
    measurement_id = world.measurement_id
    assert _post(client, local, measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    for ineligible in (world.driver, world.mechanic, world.remote):
        refused = _post(client, local, measurement_id, "ASSIGNED", "Non habilité", ineligible.user_id)
        assert refused.status_code == 404, refused.text
        assert refused.json()["code"] == "NOT_FOUND"
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    assigned = _post(client, local, measurement_id, "ASSIGNED", "Chef d'atelier S1", workshop.user_id)
    assert assigned.status_code == 200, assigned.text
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        rows = db.scalar(
            text(
                "SELECT count(*) FROM iot_wheel_review_decision "
                "WHERE tenant_id = :tenant AND action = 'ASSIGNED'"
            ),
            {"tenant": world.tenant.tenant_id},
        )
    assert rows == 1


def test_review_acknowledgement_belongs_to_assignee(client: TestClient, api: Api) -> None:
    """P01-A : la prise en compte est le fait de l'affectataire, pas d'un autre décideur."""
    world = _observation(client, api)
    local = world.local.headers
    measurement_id = world.measurement_id
    assert _post(client, local, measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    assert _post(client, local, measurement_id, "ASSIGNED", "Atelier", workshop.user_id).status_code == 200
    usurped = _post(client, local, measurement_id, "ACKNOWLEDGED", "À sa place")
    assert usurped.status_code == 403, usurped.text
    assert usurped.json()["code"] == "IOT_REVIEW_NOT_ASSIGNEE"
    admin = _post(client, world.admin.headers, measurement_id, "ACKNOWLEDGED", "Administrateur")
    assert admin.status_code == 403
    acknowledged = _post(client, workshop.headers, measurement_id, "ACKNOWLEDGED", "Pris en compte")
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json()["actor_user_id"] == str(workshop.user_id)
    resolved = _post(
        client,
        local,
        measurement_id,
        "RESOLVED",
        "Clôture par le responsable du site",
        resolution_code="TYRE_REPLACED",
    )
    assert resolved.status_code == 200, resolved.text
