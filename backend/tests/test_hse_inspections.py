"""HSE-2 — checklists, inspections, non-conformités, preuves photo (docs/LIVRAISON_HSE2.md)."""

import hashlib
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.hse import inspections
from app.legal.malware_scan import ScanVerdict
from tests.conftest import API, Account, Api, TenantFixture

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


class MemoryStore:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, *, key: str, content: bytes, content_type: str = "application/pdf") -> None:
        self.objects[key] = (content, content_type)

    def get(self, *, key: str) -> bytes:
        return self.objects[key][0]


class FakeScanner:
    verdict = ScanVerdict.CLEAN

    def scan(self, content: bytes) -> ScanVerdict:
        return self.verdict


@dataclass
class World:
    t: TenantFixture
    other: TenantFixture
    hse: Account
    hse2: Account
    ops: Account
    mechanic: Account
    mechanic_s2: Account
    other_hse: Account
    vehicle: str
    vehicle_s2: str


def _vehicle(client: TestClient, t: TenantFixture, site: str) -> str:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites[site]),
            "vehicle_category_id": category,
            "fleet_number": f"I-{uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["vehicle_id"])


@pytest.fixture(scope="module")
def w(api: Api, client: TestClient) -> World:
    t, other = api.tenant(), api.tenant()
    return World(
        t=t,
        other=other,
        hse=api.user(t, "HSE"),
        hse2=api.user(t, "HSE"),
        ops=api.user(t, "OPS_MANAGER"),
        mechanic=api.user(t, "MECHANIC", "SITE", "S1"),
        mechanic_s2=api.user(t, "MECHANIC", "SITE", "S2"),
        other_hse=api.user(other, "HSE"),
        vehicle=_vehicle(client, t, "S1"),
        vehicle_s2=_vehicle(client, t, "S2"),
    )


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> MemoryStore:
    store = MemoryStore()
    FakeScanner.verdict = ScanVerdict.CLEAN
    monkeypatch.setattr(inspections, "build_evidence_store", lambda _settings: store)
    monkeypatch.setattr(inspections, "build_evidence_scanner", lambda _settings: FakeScanner())
    return store


ITEMS = [
    {"key": "freins", "label": "Freins de service efficaces", "critical": True},
    {"key": "eclairage", "label": "Éclairage et gyrophare", "critical": False},
    {"key": "extincteur", "label": "Extincteur présent et vérifié", "critical": True},
]


def _template(client: TestClient, w: World, code: str, target: str = "VEHICLE", items=None):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/hse/checklist-templates",
        headers=w.hse.headers,
        json={"code": code, "name": f"Checklist {code}", "target_type": target, "items": items or ITEMS},
    )


def _inspect(client: TestClient, w: World, template: dict, headers=None, **extra):  # type: ignore[no-untyped-def,type-arg]
    answers = extra.pop(
        "answers",
        [{"item_key": i["key"], "result": "COMPLIANT"} for i in template["items"]],
    )
    body = {
        "site_id": str(w.t.sites["S1"]),
        "hse_checklist_template_id": template["hse_checklist_template_id"],
        "vehicle_id": w.vehicle,
        "performed_at": (datetime.now(UTC) - timedelta(minutes=30)).isoformat(),
        "answers": answers,
        **extra,
    }
    return client.post(f"{API}/hse/inspections", headers=headers or w.mechanic.headers, json=body)


def _upload(client: TestClient, headers: dict[str, str], inspection_id: str, content: bytes, ctype: str):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/hse/inspections/{inspection_id}/evidence",
        headers={**headers, "Content-Type": ctype},
        content=content,
    )


def test_template_versions_are_immutable(client: TestClient, w: World) -> None:
    code = f"PRE-{uuid.uuid4().hex[:6]}"
    v1 = _template(client, w, code).json()
    assert v1["version"] == 1 and v1["active"] is True
    v2 = _template(client, w, code, items=ITEMS[:2]).json()
    assert v2["version"] == 2
    listed = client.get(f"{API}/hse/checklist-templates", headers=w.mechanic.headers).json()
    mine = [t for t in listed if t["code"] == code]
    assert [t["version"] for t in mine] == [2]  # seule la dernière version est proposée
    everything = client.get(
        f"{API}/hse/checklist-templates", headers=w.hse.headers, params={"include_inactive": True}
    ).json()
    assert [t["version"] for t in everything if t["code"] == code] == [2, 1]
    stale = _inspect(client, w, v1)
    assert stale.status_code == 422 and stale.json()["code"] == "REFERENCE_NOT_FOUND"
    duplicate_keys = _template(client, w, f"DUP-{uuid.uuid4().hex[:4]}", items=[ITEMS[0], ITEMS[0]])
    assert duplicate_keys.status_code == 422
    assert _template(client, w, code).status_code == 201
    forbidden = client.post(
        f"{API}/hse/checklist-templates",
        headers=w.mechanic.headers,
        json={"code": "X", "name": "Interdit", "target_type": "VEHICLE", "items": ITEMS},
    )
    assert forbidden.status_code == 403
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
            with pytest.raises(DBAPIError):
                conn.execute(
                    text(
                        "UPDATE hse_checklist_template SET items = '[]'::jsonb "
                        "WHERE hse_checklist_template_id = :i"
                    ),
                    {"i": v1["hse_checklist_template_id"]},
                )
            conn.rollback()
    finally:
        engine.dispose()


def test_inspection_nonconformity_actions_and_summary(client: TestClient, w: World) -> None:
    template = _template(client, w, f"VEH-{uuid.uuid4().hex[:6]}").json()
    ok = _inspect(client, w, template)
    assert ok.status_code == 201, ok.text
    assert ok.json()["result"] == "PASS" and ok.json()["reference"].startswith("INS-")
    no_nc = client.post(
        f"{API}/hse/inspections/{ok.json()['hse_inspection_id']}/actions",
        headers=w.hse.headers,
        json={"title": "Rien", "owner_user_id": str(w.ops.user_id), "due_date": date.today().isoformat()},
    )
    assert no_nc.status_code == 422 and no_nc.json()["code"] == "HSE_NO_NONCONFORMITY"

    answers = [
        {"item_key": "freins", "result": "NON_COMPLIANT", "comment": "Course de pédale excessive"},
        {"item_key": "eclairage", "result": "NON_COMPLIANT", "comment": "Gyrophare HS"},
        {"item_key": "extincteur", "result": "NOT_APPLICABLE"},
    ]
    failed = _inspect(client, w, template, answers=answers, note="Engin consigné")
    assert failed.status_code == 201, failed.text
    inspection = failed.json()
    assert inspection["result"] == "FAIL"
    assert inspection["nonconformities"] == 2 and inspection["critical_nonconformities"] == 1
    assert inspection["answers"][0]["label"] == "Freins de service efficaces"
    iid = inspection["hse_inspection_id"]

    owners = client.get(f"{API}/hse/inspections/{iid}/action-owners", headers=w.hse.headers).json()
    assert str(w.ops.user_id) in {o["user_account_id"] for o in owners}
    created = client.post(
        f"{API}/hse/inspections/{iid}/actions",
        headers=w.hse.headers,
        json={
            "title": "Remplacer le maître-cylindre",
            "owner_user_id": str(w.ops.user_id),
            "due_date": (date.today() + timedelta(days=3)).isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    action = created.json()
    assert action["hse_inspection_id"] == iid and action["hse_incident_id"] is None
    assert action["parent_reference"] == inspection["reference"]
    # Le cycle d'action HSE-1 s'applique tel quel : réalisation par le responsable, vérification par un tiers.
    done = client.post(
        f"{API}/hse/corrective-actions/{action['hse_corrective_action_id']}/complete",
        headers={**w.ops.headers, "If-Match": f'"{action["row_version"]}"'},
        json={"completion_note": "Maître-cylindre remplacé, essai concluant"},
    )
    assert done.status_code == 200, done.text
    verified = client.post(
        f"{API}/hse/corrective-actions/{action['hse_corrective_action_id']}/decision",
        headers={**w.hse.headers, "If-Match": f'"{done.json()["row_version"]}"'},
        json={"action": "VERIFY"},
    )
    assert verified.status_code == 200 and verified.json()["status"] == "VERIFIED"
    detail = client.get(f"{API}/hse/inspections/{iid}", headers=w.hse.headers).json()
    assert detail["actions"][0]["status"] == "VERIFIED" and detail["open_actions"] == 0
    summary = client.get(f"{API}/hse/summary", headers=w.hse.headers).json()
    assert summary["inspections"] >= 2 and summary["failed_inspections"] >= 1


def test_inspection_validation(client: TestClient, w: World) -> None:
    template = _template(client, w, f"VAL-{uuid.uuid4().hex[:6]}").json()
    partial = _inspect(client, w, template, answers=[{"item_key": "freins", "result": "COMPLIANT"}])
    assert partial.status_code == 422
    unknown = [{"item_key": i["key"], "result": "COMPLIANT"} for i in template["items"]] + [
        {"item_key": "inconnu", "result": "COMPLIANT"}
    ]
    assert _inspect(client, w, template, answers=unknown).status_code == 422
    no_comment = [
        {"item_key": "freins", "result": "NON_COMPLIANT"},
        {"item_key": "eclairage", "result": "COMPLIANT"},
        {"item_key": "extincteur", "result": "COMPLIANT"},
    ]
    assert _inspect(client, w, template, answers=no_comment).status_code == 422
    assert _inspect(client, w, template, vehicle_id=None).status_code == 422
    assert _inspect(client, w, template, vehicle_id=w.vehicle_s2).json()["code"] == "REFERENCE_NOT_FOUND"
    future = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    assert _inspect(client, w, template, performed_at=future).status_code == 422
    area = _template(client, w, f"ZONE-{uuid.uuid4().hex[:6]}", target="WORK_AREA").json()
    assert _inspect(client, w, area, vehicle_id=None).status_code == 422
    assert _inspect(client, w, area, vehicle_id=None, area_note="Fosse nord, banquette 3").status_code == 201


def test_evidence_upload_scan_storage_and_access(client: TestClient, w: World, storage: MemoryStore) -> None:
    template = _template(client, w, f"PH-{uuid.uuid4().hex[:6]}").json()
    iid = _inspect(client, w, template).json()["hse_inspection_id"]
    uploaded = _upload(client, w.mechanic.headers, iid, JPEG, "image/jpeg")
    assert uploaded.status_code == 201, uploaded.text
    evidence = uploaded.json()
    assert evidence["sha256"] == hashlib.sha256(JPEG).hexdigest()
    ((key, (stored, ctype)),) = storage.objects.items()
    assert stored == JPEG
    assert key.startswith(f"hse/{w.t.tenant_id}/") and key.endswith(".jpg") and ctype == "image/jpeg"
    fetched = client.get(f"{API}/hse/evidence/{evidence['hse_evidence_id']}/content", headers=w.hse.headers)
    assert fetched.status_code == 200 and fetched.content == JPEG
    assert fetched.headers["content-type"] == "image/jpeg"
    assert (
        fetched.headers["x-content-type-options"] == "nosniff"
        and "no-store" in fetched.headers["cache-control"]
    )
    detail = client.get(f"{API}/hse/inspections/{iid}", headers=w.hse.headers).json()
    assert [e["hse_evidence_id"] for e in detail["evidence"]] == [evidence["hse_evidence_id"]]

    assert _upload(client, w.mechanic.headers, iid, PNG, "image/png").status_code == 201
    disguised = _upload(client, w.mechanic.headers, iid, b"%PDF-1.7 fake", "image/jpeg")
    assert disguised.status_code == 422
    assert _upload(client, w.mechanic.headers, iid, JPEG, "image/gif").status_code == 422
    too_big = _upload(client, w.mechanic.headers, iid, b"\xff\xd8\xff" + b"\x00" * 2_000_000, "image/jpeg")
    assert too_big.status_code == 422
    FakeScanner.verdict = ScanVerdict.INFECTED
    assert _upload(client, w.mechanic.headers, iid, JPEG, "image/jpeg").status_code == 422
    FakeScanner.verdict = ScanVerdict.ERROR
    assert _upload(client, w.mechanic.headers, iid, JPEG, "image/jpeg").status_code == 503
    assert len(storage.objects) == 2  # rien n'est stocké sans verdict CLEAN

    for headers in (w.mechanic_s2.headers, w.other_hse.headers):
        assert client.get(
            f"{API}/hse/evidence/{evidence['hse_evidence_id']}/content", headers=headers
        ).status_code in (
            403,
            404,
        )
        assert _upload(client, headers, iid, JPEG, "image/jpeg").status_code == 404
    # Le mécanicien réalise l'inspection mais ne relit pas le registre ni les photos.
    assert (
        client.get(
            f"{API}/hse/evidence/{evidence['hse_evidence_id']}/content", headers=w.mechanic.headers
        ).status_code
        == 403
    )


def test_evidence_fails_closed_without_configured_services(client: TestClient, w: World) -> None:
    template = _template(client, w, f"NC-{uuid.uuid4().hex[:6]}").json()
    iid = _inspect(client, w, template).json()["hse_inspection_id"]
    # Environnement de test : ni stockage privé ni antivirus configurés → refus explicite, rien d'enregistré.
    assert _upload(client, w.mechanic.headers, iid, JPEG, "image/jpeg").status_code == 503
    assert client.get(f"{API}/hse/inspections/{iid}", headers=w.hse.headers).json()["evidence"] == []


def test_scope_and_isolation(client: TestClient, w: World) -> None:
    template = _template(client, w, f"ISO-{uuid.uuid4().hex[:6]}").json()
    iid = _inspect(client, w, template).json()["hse_inspection_id"]
    for headers in (w.other_hse.headers,):
        assert client.get(f"{API}/hse/inspections/{iid}", headers=headers).status_code == 404
        listed = client.get(f"{API}/hse/inspections", headers=headers).json()
        assert iid not in {i["hse_inspection_id"] for i in listed["items"]}
        foreign_tpl = _inspect(client, w, template, headers=headers)
        assert foreign_tpl.status_code == 422
    s2 = _inspect(client, w, template, headers=w.mechanic_s2.headers)
    assert s2.status_code == 422 and s2.json()["code"] == "REFERENCE_NOT_FOUND"  # site S1 hors de sa portée
    other_templates = client.get(f"{API}/hse/checklist-templates", headers=w.other_hse.headers).json()
    assert template["hse_checklist_template_id"] not in {
        t["hse_checklist_template_id"] for t in other_templates
    }
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
            with pytest.raises(DBAPIError):
                conn.execute(
                    text("UPDATE hse_inspection SET result = 'PASS' WHERE hse_inspection_id = :i"), {"i": iid}
                )
            conn.rollback()
    finally:
        engine.dispose()


# --- Photos d'incident ----------------------------------------------------------------------------------


def _incident(client: TestClient, w: World, headers: dict[str, str]) -> dict:  # type: ignore[type-arg]
    resp = client.post(
        f"{API}/hse/incidents",
        headers=headers,
        json={
            "site_id": str(w.t.sites["S1"]),
            "category": "SPILL",
            "severity": "LOW",
            "title": "Fuite photographiée",
            "description": "Flaque d'huile constatée sous l'engin.",
            "occurred_at": (datetime.now(UTC) - timedelta(minutes=20)).isoformat(),
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _incident_upload(client: TestClient, headers: dict[str, str], incident_id: str, content: bytes = JPEG):  # type: ignore[no-untyped-def]
    return client.post(
        f"{API}/hse/incidents/{incident_id}/evidence",
        headers={**headers, "Content-Type": "image/jpeg"},
        content=content,
    )


def test_incident_photos_by_reporter_or_hse(client: TestClient, w: World, storage: MemoryStore) -> None:
    incident = _incident(client, w, w.mechanic.headers)
    iid = incident["hse_incident_id"]
    mine = _incident_upload(client, w.mechanic.headers, iid)
    assert mine.status_code == 201, mine.text
    assert _incident_upload(client, w.hse.headers, iid).status_code == 201
    stranger = _incident_upload(client, w.ops.headers, iid)  # peut déclarer, mais n'est ni déclarant ni HSE
    assert stranger.status_code == 403 and stranger.json()["code"] == "HSE_NOT_REPORTER"
    assert _incident_upload(client, w.mechanic.headers, iid, b"%PDF-1.7").status_code == 422
    assert _incident_upload(client, w.mechanic_s2.headers, iid).status_code == 404
    assert _incident_upload(client, w.other_hse.headers, iid).status_code == 404
    detail = client.get(f"{API}/hse/incidents/{iid}", headers=w.hse.headers).json()
    assert len(detail["evidence"]) == 2
    photo = client.get(f"{API}/hse/evidence/{mine.json()['hse_evidence_id']}/content", headers=w.hse.headers)
    assert photo.status_code == 200 and photo.content == JPEG
    assert len(storage.objects) == 2
    audit = client.get(
        f"{API}/audit-events", headers=w.t.admin.headers, params={"action": "hse.evidence.upload"}
    ).json()["items"]
    assert any(e["entity_id"] == mine.json()["hse_evidence_id"] for e in audit)


def test_incident_photos_refused_once_closed(client: TestClient, w: World, storage: MemoryStore) -> None:
    incident = _incident(client, w, w.mechanic.headers)
    url = f"{API}/hse/incidents/{incident['hse_incident_id']}"
    version = client.get(url, headers=w.hse.headers).headers["ETag"]
    cancelled = client.post(
        f"{url}/transition",
        headers={**w.hse.headers, "If-Match": version},
        json={"action": "CANCEL", "reason_code": "DUPLICATE"},
    )
    assert cancelled.status_code == 200, cancelled.text
    late = _incident_upload(client, w.mechanic.headers, incident["hse_incident_id"])
    assert late.status_code == 409 and late.json()["code"] == "HSE_INCIDENT_STATE_INVALID"
    assert storage.objects == {}


# --- Rejeu hors ligne (file terrain, Idempotency-Key) — même contrat que POST /hse/incidents -----------


def _offline_inspect(client: TestClient, headers: dict[str, str], key: str, body: dict[str, object]):  # type: ignore[no-untyped-def]
    return client.post(f"{API}/hse/inspections", headers={**headers, "Idempotency-Key": key}, json=body)


def _offline_body(w: World, template: dict, **extra: object) -> dict[str, object]:  # type: ignore[type-arg]
    return {
        "site_id": str(w.t.sites["S1"]),
        "hse_checklist_template_id": template["hse_checklist_template_id"],
        "vehicle_id": w.vehicle,
        "performed_at": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
        "answers": [{"item_key": i["key"], "result": "COMPLIANT"} for i in template["items"]],
        "note": f"Saisie hors ligne {uuid.uuid4().hex[:8]}",
        **extra,
    }


def test_offline_inspection_replay_creates_it_once(client: TestClient, w: World) -> None:
    template = _template(client, w, f"OFF-{uuid.uuid4().hex[:6]}").json()
    key = str(uuid.uuid4())
    body = _offline_body(w, template)
    first = _offline_inspect(client, w.mechanic.headers, key, body)
    assert first.status_code == 201, first.text
    assert "Idempotency-Replayed" not in first.headers
    again = _offline_inspect(client, w.mechanic.headers, key, body)
    assert again.status_code == 201 and again.headers["Idempotency-Replayed"] == "true"
    assert again.json()["hse_inspection_id"] == first.json()["hse_inspection_id"]
    assert again.json()["reference"] == first.json()["reference"]
    # Le rejeu ne consomme pas de numéro : l'inspection suivante prend le numéro immédiatement supérieur.
    following = _inspect(client, w, template)
    assert following.status_code == 201, following.text
    assert following.json()["number"] == first.json()["number"] + 1
    listed = client.get(f"{API}/hse/inspections", headers=w.hse.headers, params={"page_size": 200}).json()[
        "items"
    ]
    assert sum(1 for i in listed if i["hse_inspection_id"] == first.json()["hse_inspection_id"]) == 1
    audit = client.get(
        f"{API}/audit-events", headers=w.t.admin.headers, params={"action": "hse.inspection.create"}
    ).json()["items"]
    assert sum(1 for e in audit if e["entity_id"] == first.json()["hse_inspection_id"]) == 1
    altered = _offline_inspect(client, w.mechanic.headers, key, {**body, "note": "Autre contenu"})
    assert altered.status_code == 422 and altered.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_offline_inspection_key_is_bound_to_the_account(client: TestClient, w: World) -> None:
    template = _template(client, w, f"OFA-{uuid.uuid4().hex[:6]}").json()
    key = str(uuid.uuid4())
    body = _offline_body(w, template)
    mine = _offline_inspect(client, w.mechanic.headers, key, body).json()
    # Le même identifiant d'opération sous un autre compte ne rejoue pas l'inspection d'autrui.
    theirs = _offline_inspect(client, w.ops.headers, key, body)
    assert theirs.status_code == 201 and "Idempotency-Replayed" not in theirs.headers
    assert theirs.json()["hse_inspection_id"] != mine["hse_inspection_id"]
    assert theirs.json()["performed_by"] == str(w.ops.user_id)
    # Autre société : ni rejeu ni accès au modèle d'autrui.
    foreign = _offline_inspect(client, w.other_hse.headers, key, body)
    assert foreign.status_code in (403, 422)
    assert "Idempotency-Replayed" not in foreign.headers


def test_offline_inspection_replay_rechecks_rules_and_rolls_back(
    client: TestClient, w: World, api: Api
) -> None:
    template = _template(client, w, f"OFR-{uuid.uuid4().hex[:6]}").json()
    performer = api.user(w.t, "MECHANIC", "SITE", "S1")
    # Un échec métier annule aussi la réservation de clé : pas de clé bloquée « en cours ».
    key = str(uuid.uuid4())
    invalid = _offline_body(w, template, vehicle_id=w.vehicle_s2)
    assert _offline_inspect(client, performer.headers, key, invalid).status_code == 422
    retried = _offline_inspect(client, performer.headers, key, invalid)
    assert retried.json()["code"] == "REFERENCE_NOT_FOUND"
    # Modèle désactivé pendant que la saisie attendait le réseau : refus définitif, rien n'est créé.
    stale = _template(client, w, f"OFD-{uuid.uuid4().hex[:6]}").json()
    pending = _offline_body(w, stale)
    deactivated = client.post(
        f"{API}/hse/checklist-templates/{stale['hse_checklist_template_id']}/deactivate",
        headers=w.hse.headers,
    )
    assert deactivated.status_code == 200, deactivated.text
    refused = _offline_inspect(client, performer.headers, str(uuid.uuid4()), pending)
    assert refused.status_code == 422 and refused.json()["code"] == "REFERENCE_NOT_FOUND"
    # Rôle retiré entre la saisie hors ligne et la synchronisation : refus, rien n'est créé.
    assignment = client.get(
        f"{API}/role-assignments", headers=w.t.admin.headers, params={"user_id": str(performer.user_id)}
    ).json()["items"][0]
    revoked = client.post(
        f"{API}/role-assignments/{assignment['user_role_assignment_id']}/revoke",
        headers={**w.t.admin.headers, "If-Match": f'"{assignment["row_version"]}"'},
    )
    assert revoked.status_code == 200, revoked.text
    late_body = _offline_body(w, template)
    late = _offline_inspect(client, performer.headers, str(uuid.uuid4()), late_body)
    assert late.status_code in (401, 403)
    listed = client.get(f"{API}/hse/inspections", headers=w.hse.headers, params={"page_size": 200}).json()[
        "items"
    ]
    assert all(i["note"] != late_body["note"] and i["note"] != pending["note"] for i in listed)


def test_offline_inspection_rejects_malformed_key(client: TestClient, w: World) -> None:
    template = _template(client, w, f"OFK-{uuid.uuid4().hex[:6]}").json()
    bad = _offline_inspect(client, w.mechanic.headers, "cle invalide!", _offline_body(w, template))
    assert bad.status_code == 422


def test_parallel_uploads_do_not_exceed_the_photo_limit(
    client: TestClient, w: World, storage: MemoryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """P10-B : deux envois analysés en même temps ne dépassent pas le plafond, rien n'est stocké en trop."""
    inspection_id = _inspect(client, w, _template(client, w, "PLAFOND").json()).json()["hse_inspection_id"]
    monkeypatch.setattr(inspections, "MAX_EVIDENCE_PER_INSPECTION", 1)
    barrier = threading.Barrier(2)

    class SimultaneousScanner:
        def scan(self, _content: bytes) -> ScanVerdict:
            barrier.wait(timeout=10)
            return ScanVerdict.CLEAN

    monkeypatch.setattr(inspections, "build_evidence_scanner", lambda _settings: SimultaneousScanner())
    with ThreadPoolExecutor(2) as pool:
        uploads = [
            pool.submit(_upload, client, w.mechanic.headers, inspection_id, JPEG, "image/jpeg")
            for _ in range(2)
        ]
        statuses = sorted(u.result().status_code for u in uploads)
    assert statuses == [201, 422]
    assert len(storage.objects) == 1
