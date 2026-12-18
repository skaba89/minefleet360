"""Qualité des données industrielle (FINAL99 P9-08) : contrôles croisés, seuils, anomalies suivies.

Règles déterministes entre domaines, paramètres « valeur de travail » réglables et journalisés, anomalies
ouvertes par passage avec lignage figé, affectation et cycle en ajout seul, export CSV journalisé, tour de
contrôle, isolation société et site (RLS forcée, IDOR), aller-retour de la migration 0114.
"""

import csv
import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.data_quality import thresholds
from app.fleet.gps_models import FleetGpsPosition
from app.fuel.models import FuelIssue
from tests.conftest import API, Account, Api, TenantFixture
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_data_quality import _check, _counts, _report, _vehicle
from tests.test_dispatch import _assignment, _event
from tests.test_fuel_consumption_review import _driver as _fuel_driver
from tests.test_fuel_consumption_review import _tank
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_weighing import _loaded_mission, _ticket, _weighbridge

BASE = f"{API}/data-quality"
ANOMALIES = f"{BASE}/anomalies"
# Un engin créé sans charge utile n'a pas non plus de relevé : les tests suivent ce seul contrôle.
PAYLOAD = "VEHICLE_WITHOUT_RATED_PAYLOAD"
THRESHOLDS = f"{BASE}/thresholds"


def _ok(resp: Any, status: int = 200) -> Any:
    assert resp.status_code == status, resp.text
    return resp.json()


def _scan(client: TestClient, headers: dict[str, str], site: uuid.UUID, **body: object) -> dict[str, Any]:
    return _ok(client.post(f"{ANOMALIES}/scan", headers=headers, json={"site_id": str(site), **body}))  # type: ignore[no-any-return]


def _items(scan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["code"]: item for item in scan["items"]}


def _list(client: TestClient, headers: dict[str, str], **params: object) -> dict[str, Any]:
    return _ok(client.get(ANOMALIES, headers=headers, params=params))  # type: ignore[no-any-return]


def _set(client: TestClient, headers: dict[str, str], check: str, parameter: str, value: object) -> Any:
    return client.post(
        THRESHOLDS,
        headers=headers,
        json={
            "check_code": check,
            "parameter_code": parameter,
            "value": value,
            "reason": "Réglage de test P9-08",
        },
    )


def _owner() -> Any:
    return create_engine(get_settings().database_url(owner=True), hide_parameters=True)


# --- Contrôles croisés -------------------------------------------------------------------------------


def _age_rotations(t: TenantFixture, mission_id: str, delta: timedelta) -> None:
    """Recule une mission et ses rotations dans le temps (la règle laisse un délai après le déchargement)."""
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.execute(
            text(
                "UPDATE rotation SET loading_started_at = loading_started_at - :d, loaded_at = loaded_at - "
                ":d, "
                "unloading_started_at = unloading_started_at - :d, unloaded_at = unloaded_at - :d "
                "WHERE tenant_id = :t AND mission_id = :m"
            ),
            {"d": delta, "t": t.tenant_id, "m": mission_id},
        )
        db.commit()


def test_completed_rotation_without_valid_weighing_respects_the_grace_delay(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    bridge = _weighbridge(client, w)
    _, weighed = _loaded_mission(client, w)
    ticket = client.post(
        f"{API}/weighing-tickets",
        headers=w.ops.headers,
        json=_ticket(weighed["rotations"][0]["rotation_id"], bridge),
    )
    assert ticket.status_code == 201, ticket.text
    for event in ("ARRIVED_UNLOADING", "UNLOADED"):
        assert _event(client, w, weighed["mission_id"], event).status_code == 200
    _, missing = _loaded_mission(client, w, steps=("ARRIVED_UNLOADING", "UNLOADED"))
    _, recent = _loaded_mission(client, w, steps=("ARRIVED_UNLOADING", "UNLOADED"))
    code = "ROTATION_COMPLETED_WITHOUT_WEIGHING"
    # Déchargées à l'instant : dans le délai de 24 h (valeur de travail), rien n'est encore examiné.
    assert _counts(_report(client, w.ops.headers), code) == (0, 0, "NO_DATA")
    for mission in (weighed, missing):
        _age_rotations(w.t, mission["mission_id"], timedelta(hours=30))
    report = _report(client, w.ops.headers)
    assert _counts(report, code) == (2, 1, "TO_REVIEW")
    check = _check(report, code)
    assert check["examples"][0]["entity_id"] == missing["rotations"][0]["rotation_id"]
    assert " · rotation 1 · " in check["examples"][0]["reference"]
    assert check["parameters"] == [
        {"code": "grace_hours", "value": 24.0, "unit": "h", "origin": "VALEUR_DE_TRAVAIL"}
    ]
    # Le bon annulé ne compte plus : la rotation pesée redevient à revoir.
    voided = client.post(
        f"{API}/weighing-tickets/{ticket.json()['weighing_ticket_id']}/void",
        headers=w.ops.headers,
        json={"reason_code": "ENTRY_ERROR"},
    )
    assert voided.status_code == 200, voided.text
    assert _counts(_report(client, w.ops.headers), code) == (2, 2, "TO_REVIEW")
    assert recent["mission_id"]  # toujours dans le délai, jamais examinée


def test_completed_mission_without_completed_rotation(client: TestClient, w: World) -> None:  # noqa: F811
    code = "MISSION_COMPLETED_WITHOUT_ROTATION"
    missions = []
    for _ in range(2):
        _, mission = _loaded_mission(client, w, steps=("ARRIVED_UNLOADING", "UNLOADED"))
        assert _event(client, w, mission["mission_id"], "COMPLETED").status_code == 200
        missions.append(mission)
    assert _counts(_report(client, w.ops.headers), code) == (2, 0, "CLEAR")
    # L'API ne termine jamais une mission sans rotation : seule une écriture hors API (reprise, import) le
    # peut. Le contrôle garde l'invariant.
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text("UPDATE rotation SET status = 'ABORTED' WHERE tenant_id = :t AND mission_id = :m"),
            {"t": w.t.tenant_id, "m": missions[1]["mission_id"]},
        )
        db.commit()
    report = _report(client, w.ops.headers)
    assert _counts(report, code) == (2, 1, "TO_REVIEW")
    assert _check(report, code)["examples"][0]["entity_id"] == missions[1]["mission_id"]


def _status(client: TestClient, t: TenantFixture, vehicle: str, status: str) -> None:
    url = f"{API}/vehicles/{vehicle}"
    version = client.get(url, headers=t.admin.headers).headers["ETag"]
    resp = client.post(
        f"{url}/status",
        headers={**t.admin.headers, "If-Match": version},
        json={"status": status, "reason_code": "BREAKDOWN"},
    )
    assert resp.status_code == 200, resp.text


def _issue(
    t: TenantFixture, tank: uuid.UUID, driver: uuid.UUID, vehicle: str, decision: str | None = None
) -> None:
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        issue = FuelIssue(
            tenant_id=t.tenant_id,
            site_id=t.sites["S1"],
            fuel_tank_id=tank,
            vehicle_id=uuid.UUID(vehicle),
            driver_id=driver,
            liters=100,
            requested_at=datetime.now(UTC),
            requested_by=t.admin.user_id,
        )
        db.add(issue)
        db.flush()
        if decision is not None:
            db.execute(
                text(
                    "INSERT INTO fuel_issue_decision (tenant_id, fuel_issue_id, decision, reason_code, "
                    "decided_by) "
                    "VALUES (:t, :i, :d, 'OTHER', :u)"
                ),
                {"t": t.tenant_id, "i": issue.fuel_issue_id, "d": decision, "u": t.admin.user_id},
            )
        db.commit()


def test_fuel_issued_while_vehicle_was_out_of_service(client: TestClient, api: Api) -> None:
    t = api.tenant()
    tank, driver = _tank(client, t, "S1"), _fuel_driver(t, "S1")
    healthy, broken, refused = (_vehicle(client, t, "S1") for _ in range(3))
    _issue(t, tank, driver, healthy)
    for vehicle in (broken, refused):
        _status(client, t, vehicle, "OUT_OF_SERVICE")
    _issue(t, tank, driver, broken)
    _issue(t, tank, driver, refused, decision="REJECTED")  # refusée : aucun carburant sorti
    code = "FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE"
    report = _report(client, t.admin.headers)
    assert _counts(report, code) == (2, 1, "TO_REVIEW")
    assert _check(report, code)["domain"] == "FUEL"
    # Le statut lu est celui de l'instant de la demande : remettre l'engin en état ne l'efface pas.
    _status(client, t, broken, "IN_MAINTENANCE")
    assert _counts(_report(client, t.admin.headers), code) == (2, 1, "TO_REVIEW")
    # Un compte limité à S2 n'examine aucune sortie de S1.
    other = api.user(t, "OPS_MANAGER", "SITE", "S2")
    assert _counts(_report(client, other.headers), code) == (0, 0, "NO_DATA")


def _positions(t: TenantFixture, vehicle: str, at: list[datetime]) -> None:
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for index, recorded in enumerate(at):
            db.add(
                FleetGpsPosition(
                    tenant_id=t.tenant_id,
                    vehicle_id=uuid.UUID(vehicle),
                    site_id=t.sites["S1"],
                    device_id=f"B-{vehicle[:8]}-{index}",
                    latitude=10.0,
                    longitude=-12.0,
                    recorded_at=recorded,
                    received_at=recorded,
                )
            )
        db.commit()


def test_gps_outside_any_assignment_uses_the_company_tolerance(client: TestClient, w: World) -> None:  # noqa: F811
    code = "GPS_WITHOUT_ASSIGNMENT"
    assigned = _assignment(client, w)
    assert assigned["status"] == "ACTIVE", assigned
    free = _vehicle(client, w.t, "S1")
    now = datetime.now(UTC)
    # Dix minutes avant le début de l'affectation : couvert par la tolérance de 30 min (valeur de travail).
    _positions(w.t, assigned["vehicle_id"], [now - timedelta(minutes=10), now + timedelta(seconds=1)])
    _positions(w.t, free, [now - timedelta(minutes=5)])
    report = _report(client, w.ops.headers)
    assert _counts(report, code) == (2, 1, "TO_REVIEW")
    assert _check(report, code)["examples"][0]["entity_id"] == free
    _ok(_set(client, w.ops.headers, code, "tolerance_minutes", 0), 201)
    tightened = _check(_report(client, w.ops.headers), code)
    assert (tightened["examined"], tightened["to_review"]) == (2, 2)
    assert tightened["parameters"] == [
        {"code": "tolerance_minutes", "value": 0.0, "unit": "min", "origin": "SOCIETE"}
    ]


def _journal(t: TenantFixture, source: uuid.UUID, statuses: list[str]) -> None:
    rows = [
        {
            "t": t.tenant_id,
            "s": t.sites["S1"],
            "src": source,
            "dev": f"TRACEUR-{str(source)[:6]}",
            "status": status,
            "reason": None if status == "ACCEPTED" else "TIMESTAMP_TOO_OLD",
            "target": uuid.uuid4() if status == "ACCEPTED" else None,
            "table": "fleet_gps_position" if status == "ACCEPTED" else None,
            "digest": uuid.uuid4().hex * 2,
            "at": datetime.now(UTC) - timedelta(minutes=index),
        }
        for index, status in enumerate(statuses)
    ]
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.execute(
            text(
                "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, source_ref, device_ref, "
                "contract_id, contract_version, received_at, status, reason_code, payload_digest, "
                "target_table, "
                "target_id) VALUES (:t, :s, 'GPS_TRACKER', 'HTTP', :src, :dev, 'minefleet-json-v1', 1, :at, "
                ":status, :reason, :digest, :table, :target)"
            ),
            rows,
        )
        db.commit()


def test_tracker_rejections_are_reconciled_with_the_ingestion_journal(client: TestClient, api: Api) -> None:
    t = api.tenant()
    noisy, sound, quiet = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    _journal(t, noisy, ["ACCEPTED"] * 17 + ["REJECTED"] * 2 + ["QUARANTINED"])  # 15 % refusés
    _journal(t, sound, ["ACCEPTED"] * 18 + ["DUPLICATE"] + ["REJECTED"])  # 5 %, doublon non compté
    _journal(t, quiet, ["REJECTED"] * 5)  # trop peu de messages pour juger
    code = "GPS_TRACKER_REJECTIONS"
    report = _report(client, t.admin.headers)
    assert _counts(report, code) == (2, 1, "TO_REVIEW")
    assert _check(report, code)["examples"][0]["entity_id"] == str(noisy)
    _ok(_set(client, t.admin.headers, code, "min_messages", 5), 201)
    assert _counts(_report(client, t.admin.headers), code) == (3, 2, "TO_REVIEW")


# --- Seuils ------------------------------------------------------------------------------------------


def test_thresholds_are_working_values_until_a_company_sets_them(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    listed = _ok(client.get(THRESHOLDS, headers=a.admin.headers))["items"]
    assert {(i["check_code"], i["parameter_code"]) for i in listed} == set(thresholds.BY_KEY)
    assert {i["origin"] for i in listed} == {"VALEUR_DE_TRAVAIL"}
    assert all(i["value"] == i["default_value"] for i in listed)
    site_ops = api.user(a, "OPS_MANAGER", "SITE", "S1")
    assert _set(client, site_ops.headers, "GPS_WITHOUT_ASSIGNMENT", "tolerance_minutes", 5).status_code == 403
    for value in (-1, 721):
        assert (
            _set(client, a.admin.headers, "GPS_WITHOUT_ASSIGNMENT", "tolerance_minutes", value).status_code
            == 422
        )
    assert _set(client, a.admin.headers, "GPS_WITHOUT_ASSIGNMENT", "unknown", 5).status_code == 422
    short = client.post(
        THRESHOLDS,
        headers=a.admin.headers,
        json={
            "check_code": "GPS_WITHOUT_ASSIGNMENT",
            "parameter_code": "tolerance_minutes",
            "value": 5,
            "reason": "court",
        },
    )
    assert short.status_code == 422
    changed = _ok(_set(client, a.admin.headers, "GPS_WITHOUT_ASSIGNMENT", "tolerance_minutes", 5), 201)
    assert (changed["value"], changed["origin"], changed["reason"]) == (
        5.0,
        "SOCIETE",
        "Réglage de test P9-08",
    )
    # Une autre société garde la valeur de travail.
    other = _ok(client.get(THRESHOLDS, headers=b.admin.headers))["items"]
    assert {i["origin"] for i in other} == {"VALEUR_DE_TRAVAIL"}
    back = _ok(_set(client, a.admin.headers, "GPS_WITHOUT_ASSIGNMENT", "tolerance_minutes", None), 201)
    assert (back["value"], back["origin"]) == (30.0, "VALEUR_DE_TRAVAIL")
    events = _ok(
        client.get(
            f"{API}/audit-events", headers=a.admin.headers, params={"action": "data_quality.threshold.set"}
        )
    )["items"]
    assert len(events) == 2
    # Ajout seul : deux lignes gardées, aucune modification possible.
    with new_session() as db:
        set_tenant_context(db, a.tenant_id)
        assert db.scalar(text("SELECT count(*) FROM data_quality_threshold")) == 2
        with pytest.raises(DBAPIError):
            db.execute(text("UPDATE data_quality_threshold SET value = 1"))
        db.rollback()


def test_run_history_freezes_the_parameters_it_applied(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _ok(_set(client, t.admin.headers, "GPS_TRACKER_REJECTIONS", "max_rejected_percent", 25), 201)
    run = _ok(
        client.post(
            f"{BASE}/runs", headers={**t.admin.headers, "Idempotency-Key": uuid.uuid4().hex}, json={}
        ),
        201,
    )
    results = {r["code"]: r for r in run["results"]}
    assert {
        p["code"]: (p["value"], p["origin"]) for p in results["GPS_TRACKER_REJECTIONS"]["parameters"]
    } == {
        "min_messages": (20.0, "VALEUR_DE_TRAVAIL"),
        "max_rejected_percent": (25.0, "SOCIETE"),
    }
    assert results["VEHICLE_WITHOUT_RATED_PAYLOAD"]["parameters"] == []
    # Un réglage postérieur ne réécrit pas l'exécution passée.
    _ok(_set(client, t.admin.headers, "GPS_TRACKER_REJECTIONS", "max_rejected_percent", 50), 201)
    row = _ok(
        client.get(
            f"{BASE}/history", headers=t.admin.headers, params={"check_code": "GPS_TRACKER_REJECTIONS"}
        )
    )
    assert row["items"][0]["parameters"][1]["value"] == 25.0


# --- Anomalies suivies -------------------------------------------------------------------------------


def _without_payload(client: TestClient, t: TenantFixture, site: str, count: int) -> list[str]:
    return [_vehicle(client, t, site) for _ in range(count)]


def test_scan_opens_each_failing_row_once_with_its_lineage(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    vehicles = set(_without_payload(client, t, "S1", 3))
    _without_payload(client, t, "S2", 1)
    first = _items(_scan(client, ops.headers, t.sites["S1"], period_days=7))
    payload = first["VEHICLE_WITHOUT_RATED_PAYLOAD"]
    assert (payload["state"], payload["to_review"], payload["opened"], payload["already_tracked"]) == (
        "SCANNED",
        3,
        3,
        0,
    )
    again = _items(_scan(client, ops.headers, t.sites["S1"]))["VEHICLE_WITHOUT_RATED_PAYLOAD"]
    assert (again["opened"], again["already_tracked"]) == (0, 3)
    page = _list(client, ops.headers, check_code="VEHICLE_WITHOUT_RATED_PAYLOAD")
    assert page["total"] == 3 and {i["entity_id"] for i in page["items"]} == vehicles
    item = page["items"][0]
    assert (item["status"], item["version"], item["assignee"], item["site_id"]) == (
        "OPEN",
        1,
        None,
        str(t.sites["S1"]),
    )
    lineage = item["lineage"]
    assert (lineage["check_code"], lineage["check_version"], lineage["domain"], lineage["data_source"]) == (
        "VEHICLE_WITHOUT_RATED_PAYLOAD",
        1,
        "FLEET",
        "vehicle",
    )
    assert lineage["rule"].startswith("Engin non réformé sans charge utile")
    start = datetime.fromisoformat(lineage["period_start"])
    end = datetime.fromisoformat(lineage["period_end"])
    assert end - start == timedelta(days=7)
    events = _ok(
        client.get(
            f"{API}/audit-events", headers=t.admin.headers, params={"action": "data_quality.anomaly.scan"}
        )
    )
    assert events["total"] == 2


def test_parallel_scans_never_open_the_same_row_twice(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _without_payload(client, t, "S1", 4)
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: _scan(client, t.admin.headers, t.sites["S1"]), range(3)))
    opened = [_items(r)["VEHICLE_WITHOUT_RATED_PAYLOAD"]["opened"] for r in results]
    assert sorted(opened) == [0, 0, 4]
    assert _list(client, t.admin.headers, check_code=PAYLOAD)["total"] == 4


def _transition(client: TestClient, headers: dict[str, str], anomaly: str, **body: object) -> Any:
    return client.post(f"{ANOMALIES}/{anomaly}/transitions", headers=headers, json=body)


def _assign(client: TestClient, headers: dict[str, str], anomaly: str, user: Account, version: int) -> Any:
    return client.post(
        f"{ANOMALIES}/{anomaly}/assignments",
        headers=headers,
        json={"assignee_user_id": str(user.user_id), "version": version},
    )


def test_lifecycle_assignment_and_append_only_history(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    s1_ops, s2_ops = api.user(t, "OPS_MANAGER", "SITE", "S1"), api.user(t, "OPS_MANAGER", "SITE", "S2")
    dispatcher = api.user(t, "DISPATCHER", "SITE", "S1")
    _without_payload(client, t, "S1", 2)
    _scan(client, ops.headers, t.sites["S1"])
    first, second = (i["anomaly_id"] for i in _list(client, ops.headers, check_code=PAYLOAD)["items"])

    # Personnes désignables : droit de traitement ET lecture du module sur le site de l'anomalie.
    eligible = {
        p["user_account_id"]
        for p in _ok(client.get(f"{ANOMALIES}/{first}/assignees", headers=ops.headers))["items"]
    }
    assert {str(ops.user_id), str(s1_ops.user_id), str(t.admin.user_id)} <= eligible
    assert str(s2_ops.user_id) not in eligible and str(dispatcher.user_id) not in eligible
    for wrong in (s2_ops, dispatcher):
        assert _assign(client, ops.headers, first, wrong, 1).status_code == 422
    assigned = _ok(_assign(client, ops.headers, first, s1_ops, 1), 201)
    assert (assigned["status"], assigned["version"], assigned["assignee"]["user_account_id"]) == (
        "OPEN",
        2,
        str(s1_ops.user_id),
    )
    assert _assign(client, ops.headers, first, s1_ops, 2).status_code == 409  # déjà désigné

    # Version périmée : refus sans écriture.
    assert _transition(client, s1_ops.headers, first, action="START", version=1).status_code == 409
    started = _ok(_transition(client, s1_ops.headers, first, action="START", version=2), 201)
    assert (started["status"], started["version"]) == ("IN_PROGRESS", 3)
    assert _transition(client, s1_ops.headers, first, action="START", version=3).status_code == 409
    resolved = _ok(
        _transition(client, s1_ops.headers, first, action="RESOLVE", version=3, comment="Charge saisie"), 201
    )
    assert resolved["status"] == "RESOLVED"
    assert [e["event_type"] for e in resolved["events"]] == ["DETECTED", "ASSIGNED", "STARTED", "RESOLVED"]
    assert resolved["events"][-1]["actor"]["user_account_id"] == str(s1_ops.user_id)
    assert (
        _transition(
            client, ops.headers, first, action="IGNORE", version=4, comment="Trop tard pour ça"
        ).status_code
        == 409
    )

    # Mise à l'écart : motif obligatoire ; sans responsable, prendre en charge revient à s'en charger.
    assert _transition(client, ops.headers, second, action="IGNORE", version=1).status_code == 422
    assert (
        _transition(client, ops.headers, second, action="IGNORE", version=1, comment="court").status_code
        == 422
    )
    ignored = _ok(
        _transition(
            client, ops.headers, second, action="IGNORE", version=1, comment="Engin de démonstration fictif"
        ),
        201,
    )
    assert (ignored["status"], ignored["events"][-1]["comment"]) == (
        "IGNORED",
        "Engin de démonstration fictif",
    )

    # Nouveau passage : la donnée résolue mais toujours en défaut est rouverte, la donnée écartée ne l'est
    # pas.
    rescan = _items(_scan(client, ops.headers, t.sites["S1"]))["VEHICLE_WITHOUT_RATED_PAYLOAD"]
    assert (rescan["opened"], rescan["already_tracked"]) == (1, 1)
    assert _list(client, ops.headers, check_code=PAYLOAD, status=["OPEN", "IN_PROGRESS"])["total"] == 1
    assert _list(client, s1_ops.headers, check_code=PAYLOAD, mine=True)["total"] == 1

    audit = _ok(client.get(f"{API}/audit-events", headers=t.admin.headers, params={"page_size": 200}))[
        "items"
    ]
    actions = [e["action"] for e in audit]
    assert (
        actions.count("data_quality.anomaly.transition") == 3
        and actions.count("data_quality.anomaly.assign") == 1
    )

    # Ajout seul, même pour le propriétaire.
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        for statement in (
            "UPDATE data_quality_anomaly_event SET status = 'OPEN'",
            "DELETE FROM data_quality_anomaly",
        ):
            with pytest.raises(DBAPIError):
                db.execute(text(statement))
            db.rollback()
            set_tenant_context(db, t.tenant_id)
    owner = _owner()
    try:
        with owner.connect() as conn, pytest.raises(DBAPIError, match="append"):
            conn.execute(text("ALTER TABLE data_quality_anomaly_event NO FORCE ROW LEVEL SECURITY"))
            conn.execute(text("UPDATE data_quality_anomaly_event SET comment = 'x'"))
    finally:
        owner.dispose()


def test_concurrent_transitions_from_the_same_version_keep_one(client: TestClient, api: Api) -> None:
    t = api.tenant()
    _without_payload(client, t, "S1", 1)
    _scan(client, t.admin.headers, t.sites["S1"])
    anomaly = _list(client, t.admin.headers, check_code=PAYLOAD)["items"][0]["anomaly_id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(
            pool.map(
                lambda action: (
                    _transition(
                        client,
                        t.admin.headers,
                        anomaly,
                        action=action,
                        version=1,
                        comment="Décision concurrente",
                    ).status_code
                ),
                ("RESOLVE", "IGNORE"),
            )
        )
    assert codes == [201, 409]
    assert len(_ok(client.get(f"{ANOMALIES}/{anomaly}", headers=t.admin.headers))["events"]) == 2


# --- Isolation, masquage, IDOR -----------------------------------------------------------------------


def _weighing_anomaly(t: TenantFixture, actor: Account) -> str:
    """Anomalie d'un contrôle de pesées (module que l'administrateur de société ne lit pas)."""
    anomaly_id = uuid.uuid4()
    now = datetime.now(UTC)
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        db.execute(
            text(
                "INSERT INTO data_quality_anomaly (data_quality_anomaly_id, tenant_id, site_id, check_code, "
                "check_version, domain, data_source, entity_id, reference, parameters, period_start, "
                "period_end, "
                "detected_at, detected_by) VALUES (:id, :t, :s, 'WEIGHING_ENTERED_MANUALLY', 1, 'DISPATCH', "
                "'weighing_ticket', :e, 'T-FICTIF', '{}', :start, :now, :now, :actor)"
            ),
            {
                "id": anomaly_id,
                "t": t.tenant_id,
                "s": t.sites["S1"],
                "e": uuid.uuid4(),
                "start": now - timedelta(days=30),
                "now": now,
                "actor": actor.user_id,
            },
        )
        db.execute(
            text(
                "INSERT INTO data_quality_anomaly_event (tenant_id, data_quality_anomaly_id, seq, "
                "event_type, status, "
                "actor_user_id, occurred_at) VALUES (:t, :id, 1, 'DETECTED', 'OPEN', :actor, :now)"
            ),
            {"t": t.tenant_id, "id": anomaly_id, "actor": actor.user_id, "now": now},
        )
        db.commit()
    return str(anomaly_id)


def _strip(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k != "request_id"}


def test_other_company_other_site_and_unread_module_look_missing(client: TestClient, api: Api) -> None:
    a, b = api.tenant(), api.tenant()
    ops = api.user(a, "OPS_MANAGER")
    s2_ops = api.user(a, "OPS_MANAGER", "SITE", "S2")
    _without_payload(client, a, "S1", 1)
    _scan(client, ops.headers, a.sites["S1"])
    fleet = _list(client, ops.headers, check_code=PAYLOAD)["items"][0]["anomaly_id"]
    weighing = _weighing_anomaly(a, ops)
    assert weighing in {i["anomaly_id"] for i in _list(client, ops.headers, page_size=200)["items"]}
    # L'administrateur ne lit pas les pesées : l'anomalie de pesée n'existe pas pour lui.
    admin_view = {i["anomaly_id"] for i in _list(client, a.admin.headers, page_size=200)["items"]}
    assert fleet in admin_view and weighing not in admin_view

    missing = client.get(f"{ANOMALIES}/{uuid.uuid4()}", headers=ops.headers)
    assert missing.status_code == 404
    cases = [
        (b.admin.headers, fleet),  # autre société
        (s2_ops.headers, fleet),  # autre site
        (a.admin.headers, weighing),  # module non lu
    ]
    for headers, anomaly in cases:
        for resp in (
            client.get(f"{ANOMALIES}/{anomaly}", headers=headers),
            client.get(f"{ANOMALIES}/{anomaly}/assignees", headers=headers),
            _transition(client, headers, anomaly, action="RESOLVE", version=1),
            _assign(client, headers, anomaly, ops, 1),
        ):
            assert resp.status_code == 404 and _strip(resp.json()) == _strip(missing.json()), resp.text
    assert _list(client, b.admin.headers)["total"] == 0
    assert _list(client, s2_ops.headers)["total"] == 0
    # Filtre sur un site étranger : même 404 qu'un site inconnu.
    assert (
        client.get(ANOMALIES, headers=b.admin.headers, params={"site_id": str(a.sites["S1"])}).status_code
        == 404
    )
    assert (
        client.post(
            f"{ANOMALIES}/scan", headers=s2_ops.headers, json={"site_id": str(a.sites["S1"])}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{ANOMALIES}/scan", headers=b.admin.headers, json={"site_id": str(a.sites["S1"])}
        ).status_code
        == 404
    )
    # Rien n'a bougé.
    assert _ok(client.get(f"{ANOMALIES}/{fleet}", headers=ops.headers))["version"] == 1
    # RLS forcée : le contexte de B ne lit aucune ligne de A, et ne peut pas en écrire.
    with new_session() as db:
        set_tenant_context(db, b.tenant_id)
        for table in ("data_quality_anomaly", "data_quality_anomaly_event", "data_quality_threshold"):
            assert db.scalar(text(f"SELECT count(*) FROM {table}")) == 0  # noqa: S608
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "INSERT INTO data_quality_anomaly_event (tenant_id, data_quality_anomaly_id, seq, "
                    "event_type, "
                    "status, actor_user_id, occurred_at) VALUES (:t, :id, 2, 'RESOLVED', 'RESOLVED', :u, "
                    "now())"
                ),
                {"t": a.tenant_id, "id": fleet, "u": a.admin.user_id},
            )
        db.rollback()


def test_scan_reports_unread_modules_and_roles_without_manage_are_refused(
    client: TestClient, api: Api
) -> None:
    t = api.tenant()
    scan = _items(_scan(client, t.admin.headers, t.sites["S1"]))
    assert scan["WEIGHING_ENTERED_MANUALLY"] == {
        "code": "WEIGHING_ENTERED_MANUALLY",
        "state": "NON_AUTORISE",
        "to_review": None,
        "opened": 0,
        "already_tracked": 0,
        "truncated": False,
    }
    for role in ("DIRECTION", "AUDITOR"):
        reader = api.user(t, role)
        assert (
            client.post(
                f"{ANOMALIES}/scan", headers=reader.headers, json={"site_id": str(t.sites["S1"])}
            ).status_code
            == 403
        )
        assert client.get(ANOMALIES, headers=reader.headers).status_code == 200
    site_ops = api.user(t, "OPS_MANAGER", "SITE", "S1")
    assert client.post(f"{ANOMALIES}/scan", headers=site_ops.headers, json={}).status_code == 422


# --- Export et tour de contrôle ----------------------------------------------------------------------


def test_csv_export_carries_lineage_without_names_and_is_audited(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    _without_payload(client, t, "S1", 1)
    _scan(client, ops.headers, t.sites["S1"])
    anomaly = _list(client, ops.headers, check_code=PAYLOAD)["items"][0]
    _ok(_assign(client, ops.headers, anomaly["anomaly_id"], ops, 1), 201)
    _weighing_anomaly(t, ops)
    resp = client.get(f"{ANOMALIES}/export", headers=t.admin.headers)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    visible = _list(client, t.admin.headers)["total"]
    assert (resp.headers["X-Export-Rows"], resp.headers["X-Export-Truncated"]) == (str(visible), "false")
    body = resp.content.decode("utf-8")
    assert body.startswith("﻿")
    rows = list(csv.reader(io.StringIO(body.lstrip("﻿")), delimiter=";"))
    assert rows[0][0] == "Anomalie" and len(rows) == visible + 1
    assert "WEIGHING_ENTERED_MANUALLY" not in body  # la pesée reste masquée à l'administrateur
    line = next(dict(zip(rows[0], r, strict=True)) for r in rows[1:] if r[0] == anomaly["anomaly_id"])
    assert (line["Contrôle"], line["Affectée"], line["Tables lues"]) == (
        "VEHICLE_WITHOUT_RATED_PAYLOAD",
        "oui",
        "vehicle",
    )
    # Aucun compte ni nom : « Affectée » dit seulement oui ou non.
    assert str(ops.user_id) not in body
    events = _ok(
        client.get(
            f"{API}/audit-events", headers=t.admin.headers, params={"action": "data_quality.anomaly.export"}
        )
    )
    assert events["total"] == 1
    assert client.get(f"{ANOMALIES}/export", headers=api.user(t, "MECHANIC").headers).status_code == 403


def test_open_anomalies_are_control_tower_signals_until_closed(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    _without_payload(client, t, "S1", 1)
    _scan(client, ops.headers, t.sites["S1"])
    anomaly = _list(client, ops.headers, check_code=PAYLOAD)["items"][0]["anomaly_id"]
    weighing = _weighing_anomaly(t, ops)

    def signals(headers: dict[str, str]) -> dict[str, dict[str, Any]]:
        page = _ok(client.get(f"{API}/control-tower/signals", headers=headers, params={"page_size": 100}))
        return {
            i["signal_id"]: i
            for i in page["items"]
            if i["source"] == "DATA_QUALITY_ANOMALY" and i["code"] in (PAYLOAD, "WEIGHING_ENTERED_MANUALLY")
        }

    seen = signals(ops.headers)
    assert set(seen) == {anomaly, weighing}
    item = seen[anomaly]
    assert (item["category"], item["nature"], item["state"], item["link"]) == (
        "DATA_QUALITY",
        "STATISTICAL_OBSERVATION",
        "NEW",
        "/qualite-donnees",
    )
    assert set(signals(t.admin.headers)) == {anomaly}  # pesées non lues par l'administrateur
    _ok(_transition(client, ops.headers, anomaly, action="START", version=1), 201)
    started = signals(ops.headers)[anomaly]
    assert (started["state"], started["responsible"]["status"]) == ("IN_PROGRESS", "ASSIGNED")
    _ok(_transition(client, ops.headers, anomaly, action="RESOLVE", version=2), 201)
    assert set(signals(ops.headers)) == {weighing}


# --- Migration ---------------------------------------------------------------------------------------


def test_migration_0114_round_trip(client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    t = api.tenant()
    _without_payload(client, t, "S1", 1)
    _scan(client, t.admin.headers, t.sites["S1"])
    _ok(_set(client, t.admin.headers, "GPS_WITHOUT_ASSIGNMENT", "tolerance_minutes", 10), 201)
    _ok(
        client.post(
            f"{BASE}/runs", headers={**t.admin.headers, "Idempotency-Key": uuid.uuid4().hex}, json={}
        ),
        201,
    )
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0113")
    command.downgrade(_alembic_config(), "0113")
    owner = _owner()
    try:
        with owner.connect() as conn:
            for table in ("data_quality_anomaly", "data_quality_anomaly_event", "data_quality_threshold"):
                assert conn.scalar(text(f"SELECT to_regclass('public.{table}')")) is None
            assert (
                conn.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.columns WHERE table_name = "
                        "'data_quality_result' "
                        "AND column_name = 'parameters'"
                    )
                )
                == 0
            )
    finally:
        owner.dispose()
    command.upgrade(_alembic_config(), "head")
    # Les exécutions antérieures restent lisibles (contrôles d'avant 0114), le module repart sans anomalie.
    history = _ok(
        client.get(
            f"{BASE}/history", headers=t.admin.headers, params={"check_code": "VEHICLE_WITHOUT_RATED_PAYLOAD"}
        )
    )
    assert history["total"] == 1 and history["items"][0]["parameters"] == []
    assert _list(client, t.admin.headers)["total"] == 0
    assert (
        _items(_scan(client, t.admin.headers, t.sites["S1"]))["VEHICLE_WITHOUT_RATED_PAYLOAD"]["opened"] == 1
    )
