"""Qualité des données (P05-B) : constats exacts, droits par module, isolation site et société."""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.cli import change_iot_entitlement
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.data_quality.service import CHECKS
from app.fleet.gps_models import FleetGpsPosition
from tests.conftest import API, Api, TenantFixture
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_weighing import _weighbridge, _weighed

URL = f"{API}/data-quality/report"
ALL = {check.code for check in CHECKS}
# Modules que l'administrateur de société ne lit pas : pesées, missions, affectations (ordre de CHECKS).
NOT_READ_BY_ADMIN = [
    "WEIGHING_ENTERED_MANUALLY",
    "ROTATION_COMPLETED_WITHOUT_WEIGHING",
    "MISSION_COMPLETED_WITHOUT_ROTATION",
    "GPS_WITHOUT_ASSIGNMENT",
]


def _report(client: TestClient, headers: dict[str, str], **params: object) -> dict:  # type: ignore[type-arg]
    resp = client.get(URL, headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _check(report: dict, code: str) -> dict:  # type: ignore[type-arg]
    return next(check for check in report["checks"] if check["code"] == code)


def _counts(report: dict, code: str) -> tuple[int, int, str]:  # type: ignore[type-arg]
    check = _check(report, code)
    return check["examined"], check["to_review"], check["status"]


def _vehicle(client: TestClient, t: TenantFixture, site: str, **extra: object) -> str:
    headers = t.admin.headers
    category = client.get(f"{API}/vehicle-categories", headers=headers).json()[0]["vehicle_category_id"]
    body = {
        "site_id": str(t.sites[site]),
        "vehicle_category_id": category,
        "fleet_number": f"{site}-{uuid.uuid4().hex[:6]}",
        **extra,
    }
    resp = client.post(f"{API}/vehicles", headers=headers, json=body)
    assert resp.status_code == 201, resp.text
    return str(resp.json()["vehicle_id"])


def _reading(client: TestClient, headers: dict[str, str], vehicle: str, value: int, at: datetime) -> None:
    detail = client.get(f"{API}/vehicles/{vehicle}", headers=headers).json()
    for kind in ("HOUR_METER", "ODOMETER_KM"):
        resp = client.post(
            f"{API}/vehicles/{vehicle}/meter-readings",
            headers=headers,
            json={"meter_kind": kind, "value": value, "read_at": at.isoformat()},
        )
        if resp.status_code == 201:
            return
    raise AssertionError((detail, resp.text))


def test_empty_company_is_reported_as_no_data_not_as_clear(client: TestClient, api: Api) -> None:
    report = _report(client, api.tenant().admin.headers)
    assert {check["status"] for check in report["checks"]} == {"NO_DATA"}
    # L'administrateur ne lit ni les pesées, ni les missions, ni les affectations : contrôles annoncés non
    # exécutés, pas conformes.
    assert report["not_authorized"] == NOT_READ_BY_ADMIN
    assert {check["code"] for check in report["checks"]} | set(report["not_authorized"]) == ALL


def test_meter_and_payload_checks_separate_missing_from_stale(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    now = datetime.now(UTC)
    missing = _vehicle(client, t, "S1")
    stale = _vehicle(client, t, "S1", rated_payload_kg=30_000)
    fresh = _vehicle(client, t, "S2", rated_payload_kg=30_000)
    _reading(client, ops.headers, stale, 100, now - timedelta(days=5))
    _reading(client, ops.headers, fresh, 100, now - timedelta(hours=1))

    report = _report(client, ops.headers, period_days=2)
    assert report["not_authorized"] == []
    assert _counts(report, "VEHICLE_WITHOUT_METER_READING") == (3, 1, "TO_REVIEW")
    assert _counts(report, "VEHICLE_METER_READING_STALE") == (2, 1, "TO_REVIEW")
    assert _counts(report, "VEHICLE_WITHOUT_RATED_PAYLOAD") == (3, 1, "TO_REVIEW")
    assert _check(report, "VEHICLE_WITHOUT_METER_READING")["examples"][0]["entity_id"] == missing
    assert _check(report, "VEHICLE_METER_READING_STALE")["examples"][0]["entity_id"] == stale
    # Période plus longue : le relevé de cinq jours redevient récent, l'absence reste signalée.
    longer = _report(client, ops.headers, period_days=30)
    assert _counts(longer, "VEHICLE_METER_READING_STALE") == (2, 0, "CLEAR")
    assert _counts(longer, "VEHICLE_WITHOUT_METER_READING") == (3, 1, "TO_REVIEW")


def test_examples_are_bounded_while_the_count_stays_complete(client: TestClient, api: Api) -> None:
    t = api.tenant()
    for _ in range(7):
        _vehicle(client, t, "S1")
    check = _check(_report(client, t.admin.headers), "VEHICLE_WITHOUT_RATED_PAYLOAD")
    assert check["to_review"] == 7
    references = [example["reference"] for example in check["examples"]]
    assert len(references) == 5 and references == sorted(references)


def test_site_scope_and_company_isolation(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    own = _vehicle(client, a, "S1")
    _vehicle(client, a, "S2")
    _vehicle(client, b, "S1")
    site_ops = api.user(a, "OPS_MANAGER", "SITE", "S1")

    scoped = _check(_report(client, site_ops.headers), "VEHICLE_WITHOUT_RATED_PAYLOAD")
    assert scoped["examined"] == 1
    assert [example["entity_id"] for example in scoped["examples"]] == [own]
    assert _counts(_report(client, a.admin.headers), "VEHICLE_WITHOUT_RATED_PAYLOAD")[0] == 2
    filtered = _report(client, a.admin.headers, site_id=str(a.sites["S2"]))
    assert _counts(filtered, "VEHICLE_WITHOUT_RATED_PAYLOAD")[0] == 1

    # Site hors portée, d'une autre société ou inexistant : même réponse pour un compte de site.
    bodies = []
    for site in (a.sites["S2"], b.sites["S1"], uuid.uuid4()):
        resp = client.get(URL, headers=site_ops.headers, params={"site_id": str(site)})
        assert resp.status_code == 404
        bodies.append({k: v for k, v in resp.json().items() if k != "request_id"})
    assert bodies[0] == bodies[1] == bodies[2]
    # Un compte de portée société n'obtient aucune donnée d'un site étranger.
    foreign = client.get(URL, headers=a.admin.headers, params={"site_id": str(b.sites["S1"])})
    missing = client.get(URL, headers=a.admin.headers, params={"site_id": str(uuid.uuid4())})
    assert foreign.status_code == missing.status_code
    if foreign.status_code == 200:
        assert all(check["examined"] == 0 for check in foreign.json()["checks"])


def test_period_is_bounded_and_role_without_permission_is_refused(client: TestClient, api: Api) -> None:
    t = api.tenant()
    for days in (0, 91):
        assert client.get(URL, headers=t.admin.headers, params={"period_days": days}).status_code == 422
    mechanic = api.user(t, "MECHANIC")
    assert client.get(URL, headers=mechanic.headers).status_code == 403


def test_gps_clock_is_counted_once_per_vehicle(client: TestClient, api: Api) -> None:
    t = api.tenant()
    skewed, sound = _vehicle(client, t, "S1"), _vehicle(client, t, "S1")
    now = datetime.now(UTC)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for vehicle, flags in ((skewed, (True, True, False)), (sound, (False, None, False))):
            for index, flag in enumerate(flags):
                db.add(
                    FleetGpsPosition(
                        tenant_id=t.tenant_id,
                        vehicle_id=uuid.UUID(vehicle),
                        site_id=t.sites["S1"],
                        device_id=f"B-{vehicle[:8]}",
                        latitude=10.0,
                        longitude=-12.0,
                        recorded_at=now - timedelta(minutes=10 + index),
                        received_at=now - timedelta(minutes=5),
                        clock_skew_suspect=flag,
                    )
                )
        db.commit()
    report = _report(client, t.admin.headers)
    assert _counts(report, "GPS_CLOCK_SUSPECT") == (2, 1, "TO_REVIEW")
    assert _check(report, "GPS_CLOCK_SUSPECT")["examples"][0]["entity_id"] == skewed


def test_only_physical_sensors_need_a_wheel(client: TestClient, api: Api) -> None:
    t = api.tenant()
    assert change_iot_entitlement(t.tenant_id, True, "Qualité des données", True) == 0
    admin = t.admin.headers
    maker = client.post(f"{API}/iot/manufacturers", headers=admin, json={"name": "OEM fictif"}).json()
    common = {"manufacturer_id": maker["manufacturer_id"], "model": "Fictif"}
    for kind in ("PHYSICAL", "SIMULATED"):
        gateway = client.post(
            f"{API}/iot/gateways",
            headers=admin,
            json={
                **common,
                "site_id": str(t.sites["S1"]),
                "external_id": f"G-{kind}",
                "source_kind": kind,
            },
        ).json()["gateway_id"]
        sensor = client.post(
            f"{API}/iot/sensors",
            headers=admin,
            json={**common, "gateway_id": gateway, "external_id": f"C-{kind}", "sensor_kind": "TPMS"},
        )
        assert sensor.status_code == 201, sensor.text
    check = _check(_report(client, admin), "PHYSICAL_SENSOR_WITHOUT_WHEEL")
    assert (check["examined"], check["to_review"]) == (1, 1)
    assert check["examples"][0]["reference"] == "C-PHYSICAL"


def test_manual_weighing_is_reported_and_voided_ticket_ignored(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    bridge = _weighbridge(client, w)
    before = _counts(_report(client, w.ops.headers), "WEIGHING_ENTERED_MANUALLY")
    _weighed(client, w, bridge, "Q-1")
    manual = _weighed(client, w, bridge, "Q-2", source="MANUAL_DEGRADED", degraded_reason="WEIGHBRIDGE_DOWN")
    after = _counts(_report(client, w.ops.headers), "WEIGHING_ENTERED_MANUALLY")
    assert (after[0] - before[0], after[1] - before[1]) == (2, 1)
    voided = client.post(
        f"{API}/weighing-tickets/{manual['weighing_ticket_id']}/void",
        headers=w.ops.headers,
        json={"reason_code": "ENTRY_ERROR"},
    )
    assert voided.status_code == 200, voided.text
    final = _counts(_report(client, w.ops.headers), "WEIGHING_ENTERED_MANUALLY")
    assert (final[0] - before[0], final[1] - before[1]) == (1, 0)


def test_vehicle_whose_category_has_no_meter_is_not_examined(client: TestClient, api: Api) -> None:
    t = api.tenant()
    categories = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()
    metered = [c for c in categories if c["has_odometer"] or c["has_hour_meter"]]
    _vehicle(client, t, "S1", vehicle_category_id=metered[0]["vehicle_category_id"])
    with_meter = _vehicle(client, t, "S1", vehicle_category_id=metered[1]["vehicle_category_id"])
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.execute(
            text(
                "UPDATE vehicle_category SET has_odometer = false, has_hour_meter = false "
                "WHERE tenant_id = :t AND vehicle_category_id = :c"
            ),
            {"t": t.tenant_id, "c": metered[0]["vehicle_category_id"]},
        )
        db.commit()
    check = _check(_report(client, t.admin.headers), "VEHICLE_WITHOUT_METER_READING")
    assert (check["examined"], check["to_review"]) == (1, 1)
    assert check["examples"][0]["entity_id"] == with_meter
