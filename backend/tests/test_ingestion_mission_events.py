"""Journal d'ingestion : événements de mission et notes d'atelier rejoués (FINAL99 P12-11, migration 0120).

Par la vraie API : `POST /missions/{id}/events` avec `client_event_id` et
`POST /work-orders/{id}/progress` (action `NOTE`) avec `Idempotency-Key`. Codes HTTP inchangés ; une ligne de
journal par envoi autorisé. Puis : tardifs (repère par table cible et site), quarantaine de l'horodatage
futur, isolation par société, ajout seul, réconciliation et écarts, rattrapage idempotent,
aller-retour 0120 ↔ 0119.
Sociétés, sites, missions et ordres de travail fictifs.
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.ingestion import field_replay
from app.ingestion.cli import backfill_tenant, field_report_tenant
from app.ingestion.field_replay import dedup_key, mission_event_digest, mission_event_key
from app.ingestion.reconciliation import reconcile
from tests.conftest import API, Account, Api
from tests.test_assignment import World, _vehicle
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_iot_registry import rejected
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_maintenance import _act, _report

_COLUMNS = (
    "flow, channel, status, reason_code, site_id, source_ref, device_ref, contract_id, contract_version,"
    " source_recorded_at, received_at, dedup_key, payload_digest, target_table, target_id, watermark_at, late"
)
_CONTRACTS = ("field-mission-event", "field-work-order-note")


def _world(api: Api, client: TestClient) -> World:
    t = api.tenant()
    cats = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()
    return World(
        t,
        api.user(t, "OPS_MANAGER"),
        api.user(t, "HR"),
        api.user(t, "DISPATCHER", "SITE", "S1"),
        {c["code"]: c["vehicle_category_id"] for c in cats},
    )


@dataclass
class Pair:
    w: World
    other: World


@pytest.fixture
def p(api: Api, client: TestClient) -> Pair:
    return Pair(_world(api, client), _world(api, client))


def _journal(tenant_id: uuid.UUID) -> list[Any]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return list(
            db.execute(
                text(
                    f"SELECT {_COLUMNS} FROM ingestion_journal"  # noqa: S608
                    " WHERE flow = 'FIELD_REPLAY' AND contract_id = ANY(:c)"
                    " ORDER BY created_at, ingestion_journal_id"
                ),
                {"c": list(_CONTRACTS)},
            ).all()
        )


def _issues(tenant_id: uuid.UUID) -> list[tuple[str, str | None]]:
    return [(r.status, r.reason_code) for r in _journal(tenant_id)]


def _new_mission(client: TestClient, w: World, site: str = "S1") -> dict[str, Any]:
    created = _mission(client, w, _assignment(client, w, site), _refs(client, w, site))
    assert created.status_code == 201, created.text
    return dict(created.json())


def _created_at(client: TestClient, w: World, mission_id: str) -> datetime:
    events = client.get(f"{API}/missions/{mission_id}", headers=w.ops.headers).json()["events"]
    return datetime.fromisoformat(next(e["occurred_at"] for e in events if e["event_type"] == "CREATED"))


def _send(
    client: TestClient,
    w: World,
    mission_id: str,
    event_type: str,
    client_event_id: str | None,
    at: datetime,
    headers: dict[str, str] | None = None,
    owner: World | None = None,
) -> httpx.Response:
    """Étape de mission ; la version est lue par un responsable de la société propriétaire de la mission."""
    url = f"{API}/missions/{mission_id}"
    version = client.get(url, headers=(owner or w).ops.headers).headers["ETag"]
    body: dict[str, object] = {"event_type": event_type, "occurred_at": at.isoformat()}
    if client_event_id is not None:
        body |= {"client_event_id": client_event_id, "deferred": True}
    return client.post(
        f"{url}/events", headers={**(headers or w.ops.headers), "If-Match": version}, json=body
    )


def _event_id(response: httpx.Response, event_type: str) -> uuid.UUID:
    return uuid.UUID(
        next(e for e in response.json()["events"] if e["event_type"] == event_type)["mission_event_id"]
    )


def _now() -> datetime:
    return datetime.now(UTC)


# --- Événements de mission par la vraie API ----------------------------------------------------------------


def test_evenement_accepte_rejeu_et_identifiant_reutilise(client: TestClient, p: Pair) -> None:
    w = p.w
    mission = _new_mission(client, w)
    mid, s1 = mission["mission_id"], w.t.sites["S1"]
    cid = str(uuid.uuid4())
    at = _now()
    first = _send(client, w, mid, "DEPARTED", cid, at)
    assert first.status_code == 200, first.text
    event_id = _event_id(first, "DEPARTED")
    (row,) = _journal(w.t.tenant_id)
    assert (row.flow, row.channel, row.status, row.reason_code) == ("FIELD_REPLAY", "HTTP", "ACCEPTED", None)
    assert (row.contract_id, row.contract_version) == ("field-mission-event", 1)
    assert (row.target_table, row.target_id, row.site_id) == ("mission_event", event_id, s1)
    assert (row.source_ref, row.device_ref, row.late, row.watermark_at) == (None, None, False, None)
    assert row.dedup_key == mission_event_key(uuid.UUID(cid))
    assert row.payload_digest == mission_event_digest(uuid.UUID(mid), "DEPARTED", uuid.UUID(cid))
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        stored = db.execute(
            text("SELECT occurred_at, recorded_at FROM mission_event WHERE mission_event_id = :e"),
            {"e": event_id},
        ).one()
    # Horodatage métier stocké, réception = enregistrement de l'événement : le journal se recoupe avec lui.
    assert (row.source_recorded_at, row.received_at) == (stored.occurred_at, stored.recorded_at)

    # Renvoi (réponse perdue) : aucun doublon, une ligne DUPLICATE qui désigne l'événement existant.
    again = _send(client, w, mid, "DEPARTED", cid, at)
    assert again.status_code == 200
    # Même identifiant pour un autre type d'événement : conflit, refus classé comme clé réutilisée.
    other_type = _send(client, w, mid, "ARRIVED_LOADING", cid, _now())
    assert other_type.status_code == 409 and other_type.json()["code"] == "CONFLICT"
    # Même identifiant sur une autre mission de la société : contrainte d'unicité, même classement.
    second = _new_mission(client, w)
    elsewhere = _send(client, w, second["mission_id"], "DEPARTED", cid, _now())
    assert elsewhere.status_code == 409, elsewhere.text
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code) for r in rows] == [
        ("ACCEPTED", None),
        ("DUPLICATE", "DUPLICATE_KEY"),
        ("REJECTED", "IDEMPOTENCY_KEY_REUSED"),
        ("REJECTED", "IDEMPOTENCY_KEY_REUSED"),
    ]
    assert (rows[1].target_table, rows[1].target_id, rows[1].site_id) == ("mission_event", event_id, s1)
    assert all(r.target_id is None and r.late is None for r in rows[2:])
    assert {r.dedup_key for r in rows} == {row.dedup_key}
    assert rows[2].payload_digest != row.payload_digest
    # Ni compte, ni identifiant client, ni mission en clair dans le journal.
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        docs = db.execute(text("SELECT to_jsonb(j)::text FROM ingestion_journal j")).scalars().all()
    for doc in docs:
        assert cid not in doc and str(w.ops.user_id) not in doc and mid not in doc
    # Sans identifiant client, l'étape en ligne n'est pas un envoi de la file terrain : rien n'est journalisé.
    plain = _new_mission(client, w)
    assert _event(client, w, plain["mission_id"], "DEPARTED").status_code == 200
    assert len(_journal(w.t.tenant_id)) == 4


def test_tardifs_quarantaine_et_refus(client: TestClient, p: Pair) -> None:
    w = p.w
    a, b = _new_mission(client, w), _new_mission(client, w)
    b_created = _created_at(client, w, b["mission_id"])
    a_at = _now()
    assert _send(client, w, a["mission_id"], "DEPARTED", str(uuid.uuid4()), a_at).status_code == 200
    # Autre mission du même site, étape observée plus tôt : acceptée et marquée tardive (aucun seuil).
    b_at = b_created + timedelta(milliseconds=1)
    assert b_at < a_at
    assert _send(client, w, b["mission_id"], "DEPARTED", str(uuid.uuid4()), b_at).status_code == 200
    # Autre site : repère distinct, une étape plus ancienne n'y est pas tardive.
    c = _new_mission(client, w, "S2")
    c_at = _created_at(client, w, c["mission_id"]) + timedelta(milliseconds=1)
    assert _send(client, w, c["mission_id"], "DEPARTED", str(uuid.uuid4()), c_at).status_code == 200
    rows = _journal(w.t.tenant_id)
    s1, s2 = w.t.sites["S1"], w.t.sites["S2"]
    assert [(r.status, r.site_id, r.late, r.watermark_at) for r in rows] == [
        ("ACCEPTED", s1, False, None),
        ("ACCEPTED", s1, True, rows[0].source_recorded_at),
        ("ACCEPTED", s2, False, None),
    ]
    assert rows[1].source_recorded_at == b_at

    # Horodatage futur : refus de l'API inchangé, quarantaine dans le journal (horloge du terminal suspecte).
    cid = str(uuid.uuid4())
    future = _send(client, w, a["mission_id"], "ARRIVED_LOADING", cid, _now() + timedelta(hours=1))
    assert future.status_code == 422 and future.json()["details"][0]["field"] == "occurred_at"
    # Étape incompatible avec l'état : refus métier.
    twice = _send(client, w, a["mission_id"], "DEPARTED", str(uuid.uuid4()), _now())
    assert twice.status_code == 409 and twice.json()["code"] == "MISSION_STATE_INVALID"
    # Répartiteur limité à S1 sur une mission de S2 : introuvable pour lui.
    hidden = _send(
        client, w, c["mission_id"], "ARRIVED_LOADING", str(uuid.uuid4()), _now(), w.dispatcher.headers
    )
    assert hidden.status_code == 404
    # Le terminal renvoie l'élément en quarantaine quand son horloge est revenue : accepté.
    assert _send(client, w, a["mission_id"], "ARRIVED_LOADING", cid, _now()).status_code == 200
    tail = _journal(w.t.tenant_id)[3:]
    assert [(r.status, r.reason_code, r.site_id) for r in tail] == [
        ("QUARANTINED", "EVENT_TIME_FUTURE", s1),
        ("REJECTED", "BUSINESS_CONFLICT", s1),
        ("REJECTED", "REFERENCE_NOT_FOUND", s2),
        ("ACCEPTED", None, s1),
    ]
    assert all(r.target_id is None and r.late is None for r in tail[:3])
    day = _now().date()
    with new_session() as db:
        report = field_report_tenant(db, w.t.tenant_id, start=day, end=day)
    lateness = sorted(
        (str(r.site_id), r.accepted, r.late)  # type: ignore[union-attr]
        for r in report
        if r.as_json()["kind"] == "lateness" and r.target_table == "mission_event"
    )
    assert lateness == sorted([(str(s1), 3, 1), (str(s2), 1, 0)])


def test_panne_du_journal_ne_change_pas_le_refus(
    client: TestClient, p: Pair, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Any:
        raise RuntimeError("base de trace indisponible")

    mission = _new_mission(client, p.w)
    monkeypatch.setattr("app.ingestion.journal.new_detached_session", broken)
    refused = _send(client, p.w, mission["mission_id"], "LOADED", str(uuid.uuid4()), _now())
    assert refused.status_code == 409 and refused.json()["code"] == "MISSION_STATE_INVALID"
    assert _journal(p.w.t.tenant_id) == []


# --- Notes d'atelier ----------------------------------------------------------------------------------------


def _assigned_order(client: TestClient, w: World, chief: Account) -> str:
    oid = str(_report(client, w, _vehicle(client, w)).json()["work_order_id"])
    assert _act(client, "decision", oid, chief.headers, action="APPROVE").status_code == 200
    assigned = _act(client, "decision", oid, chief.headers, action="ASSIGN", assigned_to=str(chief.user_id))
    assert assigned.status_code == 200, assigned.text
    return oid


def _note(
    client: TestClient, chief: Account, oid: str, key: str, body: dict[str, Any], version: str | None = None
) -> httpx.Response:
    """Note d'atelier ; un rejeu renvoie la commande persistée telle quelle, version comprise."""
    url = f"{API}/work-orders/{oid}"
    version = version or client.get(url, headers=chief.headers).headers["ETag"]
    response: httpx.Response = client.post(
        f"{url}/progress", headers={**chief.headers, "If-Match": version, "Idempotency-Key": key}, json=body
    )
    return response


def _noted(tenant_id: uuid.UUID, oid: str) -> list[uuid.UUID]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return list(
            db.execute(
                text(
                    "SELECT work_order_event_id FROM work_order_event"
                    " WHERE work_order_id = :o AND event_type = 'NOTED' ORDER BY occurred_at"
                ),
                {"o": oid},
            ).scalars()
        )


def test_note_atelier_acceptee_rejouee_et_refusee(client: TestClient, p: Pair, api: Api) -> None:
    w = p.w
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    oid = _assigned_order(client, w, chief)
    key = str(uuid.uuid4())
    body = {"action": "NOTE", "work_done": "Contrôle des freins hors ligne (fictif)"}
    version = client.get(f"{API}/work-orders/{oid}", headers=chief.headers).headers["ETag"]
    first = _note(client, chief, oid, key, body, version)
    assert first.status_code == 200, first.text
    (noted,) = _noted(w.t.tenant_id, oid)
    (row,) = _journal(w.t.tenant_id)
    assert (row.status, row.contract_id, row.target_table, row.target_id) == (
        "ACCEPTED",
        "field-work-order-note",
        "work_order_event",
        noted,
    )
    assert (row.site_id, row.late, row.dedup_key) == (w.t.sites["S1"], False, dedup_key(chief.user_id, key))
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        record = db.execute(
            text("SELECT request_hash, created_at FROM idempotency_record WHERE idempotency_key = :k"),
            {"k": key},
        ).one()
    assert row.payload_digest == bytes(record.request_hash).hex() and row.received_at == record.created_at
    # Rejeu : réponse identique, aucun nouvel événement ; la ligne DUPLICATE désigne l'événement accepté.
    assert _note(client, chief, oid, key, body, version).status_code == 200
    assert _noted(w.t.tenant_id, oid) == [noted]
    reused = _note(client, chief, oid, key, {**body, "work_done": "Autre texte"}, version)
    assert reused.status_code == 422 and reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    unsupported = _note(client, chief, oid, str(uuid.uuid4()), {"action": "START"})
    assert unsupported.status_code == 422
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code, r.target_id, r.site_id) for r in rows] == [
        ("ACCEPTED", None, noted, w.t.sites["S1"]),
        ("DUPLICATE", "DUPLICATE_KEY", noted, w.t.sites["S1"]),
        ("REJECTED", "IDEMPOTENCY_KEY_REUSED", None, w.t.sites["S1"]),
        ("REJECTED", "VALIDATION_FAILED", None, w.t.sites["S1"]),
    ]
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        docs = db.execute(text("SELECT to_jsonb(j)::text FROM ingestion_journal j")).scalars().all()
    for doc in docs:
        assert key not in doc and str(chief.user_id) not in doc and "freins" not in doc


# --- Isolation et ajout seul -------------------------------------------------------------------------------


def test_isolation_entre_societes_et_ajout_seul(client: TestClient, p: Pair) -> None:
    mine, theirs = _new_mission(client, p.w), _new_mission(client, p.other)
    cid = str(uuid.uuid4())
    # Même identifiant client dans deux sociétés : deux acceptations distinctes, chacune chez soi.
    assert _send(client, p.w, mine["mission_id"], "DEPARTED", cid, _now()).status_code == 200
    assert _send(client, p.other, theirs["mission_id"], "DEPARTED", cid, _now()).status_code == 200
    # Mission d'une autre société : introuvable, refus journalisé chez l'appelant sans le site étranger.
    foreign = _send(
        client, p.other, mine["mission_id"], "ARRIVED_LOADING", str(uuid.uuid4()), _now(), owner=p.w
    )
    assert foreign.status_code == 404
    rows, other_rows = _journal(p.w.t.tenant_id), _journal(p.other.t.tenant_id)
    assert [(r.status, r.site_id) for r in rows] == [("ACCEPTED", p.w.t.sites["S1"])]
    assert [(r.status, r.reason_code, r.site_id) for r in other_rows] == [
        ("ACCEPTED", None, p.other.t.sites["S1"]),
        ("REJECTED", "REFERENCE_NOT_FOUND", None),
    ]
    day = _now().date()
    with new_session() as db:
        report = field_report_tenant(db, p.other.t.tenant_id, start=day, end=day)
    assert {r.site_id for r in report} == {p.other.t.sites["S1"]}
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(
                text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(p.other.t.tenant_id)}
            )
            target = rows[0].target_id
            assert (
                conn.scalar(text("SELECT app.field_replay_target_site('mission_event', :i)"), {"i": target})
                is None
            )
            keyed = conn.execute(
                text("SELECT target_id FROM app.field_replay_keyed_rows(now() - interval '1 day', now())")
            ).scalars()
            assert target not in set(keyed)
            with rejected(conn, "42501"):
                conn.execute(
                    text(
                        "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id,"
                        " contract_version, received_at, status, reason_code, dedup_key, payload_digest)"
                        " VALUES (:t, 'FIELD_REPLAY', 'HTTP', 'field-mission-event', 1, now(), 'REJECTED',"
                        " 'VALIDATION_FAILED', :k, :d)"
                    ),
                    {"t": p.w.t.tenant_id, "k": "e:" + "0" * 64, "d": "a" * 64},
                )
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(p.w.t.tenant_id)})
            # Ajout seul pour mf_app : ni modification ni suppression.
            with rejected(conn, "42501"):
                conn.execute(
                    text("UPDATE ingestion_journal SET late = true WHERE contract_id = 'field-mission-event'")
                )
            with rejected(conn, "42501"):
                conn.execute(text("DELETE FROM ingestion_journal WHERE contract_id = 'field-mission-event'"))
            # Contraintes : clé `k:` pour un événement de mission, contrat incohérent ou inconnu.
            insert = (
                "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id, contract_version,"
                " received_at, status, reason_code, dedup_key, payload_digest, target_table, target_id)"
                " VALUES (:t, 'FIELD_REPLAY', 'HTTP', :c, 1, now(), 'DUPLICATE', 'DUPLICATE_KEY',"
                " :k, :d, :tt, :ti)"
            )
            for contract, key, table in (
                ("field-mission-event", "k:" + "0" * 64, None),
                ("field-hse-incident", "e:" + "0" * 64, None),
                ("field-work-order", "k:" + "0" * 64, "mission_event"),
                ("field-work-order-note", "k:" + "0" * 64, "work_order"),
                ("field-unknown", "k:" + "0" * 64, None),
            ):
                with rejected(conn, "23514"):
                    conn.execute(
                        text(insert),
                        {
                            "t": p.w.t.tenant_id,
                            "c": contract,
                            "k": key,
                            "d": "a" * 64,
                            "tt": table,
                            "ti": uuid.uuid4() if table else None,
                        },
                    )
            conn.rollback()
    finally:
        engine.dispose()


# --- Réconciliation, écarts, rattrapage --------------------------------------------------------------------


def test_reconciliation_ecarts_et_rattrapage(
    client: TestClient, p: Pair, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = p.w
    tenant, day, s1 = w.t.tenant_id, _now().date(), w.t.sites["S1"]
    kept, lost = _new_mission(client, w), _new_mission(client, w)
    assert _send(client, w, kept["mission_id"], "DEPARTED", str(uuid.uuid4()), _now()).status_code == 200
    lost_cid = str(uuid.uuid4())
    chief = api.user(w.t, "WORKSHOP_CHIEF")
    oid = _assigned_order(client, w, chief)
    assert (
        _note(client, chief, oid, str(uuid.uuid4()), {"action": "NOTE", "work_done": "Note 1"}).status_code
        == 200
    )
    lost_key = str(uuid.uuid4())
    # Étape et note créées sans trace d'acceptation (panne simulée du crochet de journal).
    with monkeypatch.context() as patched:
        patched.setattr(field_replay.MissionEventReplay, "accepted", lambda *_args: None)
        patched.setattr(field_replay.FieldReplay, "_complete", lambda *_args: None)
        sent = _send(client, w, lost["mission_id"], "DEPARTED", lost_cid, _now())
        assert sent.status_code == 200
        assert (
            _note(client, chief, oid, lost_key, {"action": "NOTE", "work_done": "Note 2"}).status_code == 200
        )
    lost_event = _event_id(sent, "DEPARTED")
    lost_note = _noted(tenant, oid)[-1]
    with new_session() as db:
        set_tenant_context(db, tenant)
        (row,) = [r for r in reconcile(db, start=day, end=day) if r.flow == "FIELD_REPLAY"]
    assert (row.site_id, row.accepted, row.target_rows) == (s1, 2, 4)
    assert (row.accepted_missing_in_target, row.target_rows_without_journal) == (0, 2)
    with new_session() as db:
        gaps = [r.as_json() for r in field_report_tenant(db, tenant, start=day, end=day)]
    assert sorted(
        (g["gap"], g["target_table"], g["target_id"]) for g in gaps if g["kind"] == "gap"
    ) == sorted(
        [
            ("TARGET_WITHOUT_JOURNAL", "mission_event", str(lost_event)),
            ("TARGET_WITHOUT_JOURNAL", "work_order_event", str(lost_note)),
        ]
    )
    # À blanc : comptes seulement.
    dry = backfill_tenant(tenant, start=day, end=day, apply=False)
    assert (dry.missing, dry.inserted, dry.target_missing) == (2, 0, 0)
    assert len(_journal(tenant)) == 2
    # Réel puis relancé : deux insertions, puis aucune ; aucune donnée métier recréée.
    assert backfill_tenant(tenant, start=day, end=day, apply=True).inserted == 2
    assert backfill_tenant(tenant, start=day, end=day, apply=True).inserted == 0
    backfilled = {r.target_id: r for r in _journal(tenant) if r.channel == "BACKFILL"}
    assert set(backfilled) == {lost_event, lost_note}
    event_row, note_row = backfilled[lost_event], backfilled[lost_note]
    # Mêmes clé et empreinte que l'envoi en direct ; aucun horodatage métier ni repère inventé.
    assert (event_row.contract_id, event_row.dedup_key, event_row.payload_digest) == (
        "field-mission-event",
        mission_event_key(uuid.UUID(lost_cid)),
        mission_event_digest(uuid.UUID(lost["mission_id"]), "DEPARTED", uuid.UUID(lost_cid)),
    )
    assert (note_row.contract_id, note_row.dedup_key) == (
        "field-work-order-note",
        dedup_key(chief.user_id, lost_key),
    )
    assert {(r.status, r.source_recorded_at, r.late, r.site_id) for r in backfilled.values()} == {
        ("ACCEPTED", None, None, s1)
    }
    with new_session() as db:
        set_tenant_context(db, tenant)
        (after,) = [r for r in reconcile(db, start=day, end=day) if r.flow == "FIELD_REPLAY"]
    assert (after.accepted, after.target_rows, after.target_rows_without_journal) == (4, 4, 0)


def test_cles_identiques_en_python_et_en_base() -> None:
    cid, mid = uuid.uuid4(), uuid.uuid4()
    with new_session() as db:
        key, digest = db.execute(
            text(
                "SELECT 'e:' || encode(sha256(convert_to(CAST(:c AS uuid)::text, 'UTF8')), 'hex'),"
                " encode(sha256(convert_to(CAST(:m AS uuid)::text || ':DEPARTED:' || CAST(:c AS uuid)::text,"
                " 'UTF8')), 'hex')"
            ),
            {"c": str(cid), "m": str(mid)},
        ).one()
    assert key == mission_event_key(cid) == "e:" + hashlib.sha256(str(cid).encode()).hexdigest()
    assert digest == mission_event_digest(mid, "DEPARTED", cid)


# --- Migration ---------------------------------------------------------------------------------------------


def test_migration_aller_retour_0120(client: TestClient, p: Pair, monkeypatch: pytest.MonkeyPatch) -> None:
    w = p.w
    mission = _new_mission(client, w)
    assert _send(client, w, mission["mission_id"], "DEPARTED", str(uuid.uuid4()), _now()).status_code == 200
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        before_0119 = db.scalar(
            text("SELECT count(*) FROM ingestion_journal WHERE contract_id <> ALL(:c)"),
            {"c": list(_CONTRACTS)},
        )
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0119")
    assert len(_journal(w.t.tenant_id)) == 1
    command.downgrade(_alembic_config(), "0119")
    owner = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT to_regclass('public.ix_me_client_event_recorded')")) is None
            assert (
                conn.scalar(
                    text(
                        "SELECT count(*) FROM pg_constraint"
                        " WHERE conname = 'ck_ingestion_journal_field_contract'"
                    )
                )
                == 0
            )
            for name in ("field_replay_keyed_rows", "field_replay_target_site", "field_replay_gaps"):
                body = conn.scalar(text("SELECT prosrc FROM pg_proc WHERE proname = :n"), {"n": name})
                assert body is not None and "mission_event" not in body and "work_order_event" not in body
            # Seules les lignes des deux nouveaux contrats sont supprimées ; trigger et RLS forcée rétablis.
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM ingestion_journal WHERE contract_id = ANY(:c)"),
                    {"c": list(_CONTRACTS)},
                )
                == 0
            )
            assert (
                conn.scalar(
                    text("SELECT tgenabled FROM pg_trigger WHERE tgname = 'tg_ingestion_journal_append_only'")
                )
                == "O"
            )
            assert conn.scalar(
                text("SELECT relforcerowsecurity FROM pg_class WHERE relname = 'ingestion_journal'")
            )
    finally:
        owner.dispose()
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        assert (
            db.scalar(
                text("SELECT count(*) FROM ingestion_journal WHERE contract_id <> ALL(:c)"),
                {"c": list(_CONTRACTS)},
            )
            == before_0119
        )
    command.upgrade(_alembic_config(), "head")
    assert _journal(w.t.tenant_id) == []
    assert (
        _send(client, w, mission["mission_id"], "ARRIVED_LOADING", str(uuid.uuid4()), _now()).status_code
        == 200
    )
    assert _issues(w.t.tenant_id) == [("ACCEPTED", None)]
