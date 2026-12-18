"""Journal d'ingestion des saisies terrain rejouées (FINAL99 P11-09, migration 0119) sur PostgreSQL réel.

Chaque issue passe par la vraie API (`POST /hse/incidents` et `POST /hse/inspections` avec
`Idempotency-Key`) : codes HTTP inchangés, une ligne de journal par envoi authentifié et autorisé. Puis :
tardifs (repère par saisie et site), quarantaine de l'horodatage futur, isolation par société,
réconciliation et écarts, rattrapage idempotent, aller-retour de migration.
Sociétés, sites et incidents fictifs.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.errors import AppError
from app.core.tenancy import set_tenant_context
from app.ingestion import field_replay
from app.ingestion.cli import backfill_tenant, field_report_tenant
from app.ingestion.field_replay import classify, dedup_key
from app.ingestion.reconciliation import reconcile
from tests.conftest import API, Account, Api, TenantFixture
from tests.test_hse_inspections import ITEMS
from tests.test_iot_registry import rejected
from tests.test_iot_review_decision_migration_0106 import _alembic_config

_COLUMNS = (
    "flow, channel, status, reason_code, site_id, source_ref, device_ref, contract_id, contract_version,"
    " source_recorded_at, received_at, dedup_key, payload_digest, target_table, target_id, watermark_at, late"
)


@dataclass
class World:
    t: TenantFixture
    other: TenantFixture
    reporter: Account  # répartiteur limité au site S1
    hse: Account  # HSE, toute la société
    other_hse: Account


@pytest.fixture
def w(api: Api) -> World:
    t, other = api.tenant(), api.tenant()
    return World(
        t=t,
        other=other,
        reporter=api.user(t, "DISPATCHER", "SITE", "S1"),
        hse=api.user(t, "HSE"),
        other_hse=api.user(other, "HSE"),
    )


def _body(site: uuid.UUID, occurred_at: datetime, **extra: object) -> dict[str, object]:
    return {
        "site_id": str(site),
        "category": "SPILL",
        "severity": "LOW",
        "title": "Fuite saisie hors ligne",
        "description": "Flaque d'huile constatée sans réseau sur la piste (donnée fictive).",
        "occurred_at": occurred_at.isoformat(),
        **extra,
    }


def _send(client: TestClient, who: Account, key: str | None, body: dict[str, object]) -> httpx.Response:
    headers = {**who.headers, **({"Idempotency-Key": key} if key else {})}
    return client.post(f"{API}/hse/incidents", headers=headers, json=body)


def _journal(tenant_id: uuid.UUID) -> list[Any]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return list(
            db.execute(
                text(
                    f"SELECT {_COLUMNS} FROM ingestion_journal"  # noqa: S608
                    " WHERE flow = 'FIELD_REPLAY' ORDER BY created_at, ingestion_journal_id"
                )
            ).all()
        )


def _issues(tenant_id: uuid.UUID) -> list[tuple[str, str | None]]:
    return [(r.status, r.reason_code) for r in _journal(tenant_id)]


def _ago(**delta: float) -> datetime:
    return datetime.now(UTC) - timedelta(**delta)


def _owner() -> Any:
    return create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)


# --- Issues par la vraie API ------------------------------------------------------------------------------


def test_acceptation_rejeu_et_cle_reutilisee(client: TestClient, w: World) -> None:
    key = str(uuid.uuid4())
    occurred = _ago(hours=2)
    body = _body(w.t.sites["S1"], occurred)
    first = _send(client, w.reporter, key, body)
    assert first.status_code == 201, first.text
    incident_id = uuid.UUID(first.json()["hse_incident_id"])
    (row,) = _journal(w.t.tenant_id)
    assert (row.flow, row.channel, row.status, row.reason_code) == ("FIELD_REPLAY", "HTTP", "ACCEPTED", None)
    assert (row.contract_id, row.contract_version) == ("field-hse-incident", 1)
    assert (row.target_table, row.target_id, row.site_id) == ("hse_incident", incident_id, w.t.sites["S1"])
    assert (row.source_ref, row.device_ref) == (None, None)
    assert row.source_recorded_at == occurred
    assert (row.late, row.watermark_at) == (False, None)
    assert row.dedup_key == dedup_key(w.reporter.user_id, key)
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        record = db.execute(
            text("SELECT request_hash, created_at FROM idempotency_record WHERE idempotency_key = :k"),
            {"k": key},
        ).one()
    # Même empreinte que la clé de rejeu, même instant de réception : le journal se recoupe avec elle.
    assert row.payload_digest == bytes(record.request_hash).hex()
    assert row.received_at == record.created_at

    again = _send(client, w.reporter, key, body)
    assert again.status_code == 201 and again.headers["Idempotency-Replayed"] == "true"
    altered = _send(client, w.reporter, key, {**body, "severity": "HIGH"})
    assert altered.status_code == 422 and altered.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code) for r in rows] == [
        ("ACCEPTED", None),
        ("DUPLICATE", "DUPLICATE_KEY"),
        ("REJECTED", "IDEMPOTENCY_KEY_REUSED"),
    ]
    assert (rows[1].target_table, rows[1].target_id, rows[1].site_id) == (
        "hse_incident",
        incident_id,
        w.t.sites["S1"],
    )
    assert {r.dedup_key for r in rows} == {row.dedup_key}
    # Ni compte, ni clé, ni texte saisi en clair dans le journal.
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        docs = db.execute(text("SELECT to_jsonb(j)::text FROM ingestion_journal j")).scalars().all()
    for doc in docs:
        assert str(w.reporter.user_id) not in doc and key not in doc and "Flaque" not in doc
    # Sans clé de rejeu, la saisie en ligne n'est pas un envoi de la file terrain : rien n'est journalisé.
    assert _send(client, w.reporter, None, _body(w.t.sites["S1"], _ago(hours=1))).status_code == 201
    assert len(_journal(w.t.tenant_id)) == 3


def test_tardifs_par_saisie_et_par_site(client: TestClient, w: World) -> None:
    s1, s2 = w.t.sites["S1"], w.t.sites["S2"]
    first, older, newer, other_site = _ago(hours=1), _ago(hours=5), _ago(minutes=30), _ago(hours=8)
    for at in (first, older, newer):
        assert _send(client, w.reporter, str(uuid.uuid4()), _body(s1, at)).status_code == 201
    # Autre site : repère distinct, un événement ancien n'y est pas tardif.
    assert _send(client, w.hse, str(uuid.uuid4()), _body(s2, other_site)).status_code == 201
    rows = _journal(w.t.tenant_id)
    assert [(r.site_id, r.late, r.watermark_at) for r in rows] == [
        (s1, False, None),
        (s1, True, first),
        (s1, False, first),
        (s2, False, None),
    ]
    # Un tardif reste accepté : c'est un constat d'ordre, pas un refus.
    assert {r.status for r in rows} == {"ACCEPTED"}
    day = datetime.now(UTC).date()
    with new_session() as db:
        report = field_report_tenant(db, w.t.tenant_id, start=day, end=day)
    assert sorted(
        (str(r.site_id), r.accepted, r.late, r.watermark_at)  # type: ignore[union-attr]
        for r in report
        if r.as_json()["kind"] == "lateness"
    ) == sorted([(str(s1), 3, 1, newer), (str(s2), 1, 0, other_site)])


def test_quarantaine_refus_metier_et_site_etranger(client: TestClient, w: World) -> None:
    s1 = w.t.sites["S1"]
    future = _send(client, w.reporter, str(uuid.uuid4()), _body(s1, datetime.now(UTC) + timedelta(hours=1)))
    assert future.status_code == 422, future.text
    # Site hors du périmètre du répartiteur (S2), puis site d'une autre société : refus métier.
    out_of_scope = _send(client, w.reporter, str(uuid.uuid4()), _body(w.t.sites["S2"], _ago(hours=1)))
    assert out_of_scope.status_code == 422 and out_of_scope.json()["code"] == "REFERENCE_NOT_FOUND"
    foreign = _send(client, w.reporter, str(uuid.uuid4()), _body(w.other.sites["S1"], _ago(hours=1)))
    assert foreign.status_code == 422 and foreign.json()["code"] == "REFERENCE_NOT_FOUND"
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code) for r in rows] == [
        ("QUARANTINED", "EVENT_TIME_FUTURE"),
        ("REJECTED", "REFERENCE_NOT_FOUND"),
        ("REJECTED", "REFERENCE_NOT_FOUND"),
    ]
    # Aucune ligne produite, aucun repère ; le site d'une autre société n'est jamais recopié.
    assert all(r.target_id is None and r.late is None and r.watermark_at is None for r in rows)
    assert [r.site_id for r in rows] == [s1, w.t.sites["S2"], None]
    listed = client.get(f"{API}/hse/incidents", headers=w.hse.headers).json()
    assert listed["total"] == 0
    # La file du terminal peut renvoyer le même élément quand l'horloge est revenue : il est accepté.
    key = str(uuid.uuid4())
    body = _body(s1, _ago(minutes=1))
    assert _send(client, w.reporter, key, body).status_code == 201
    assert _issues(w.t.tenant_id)[-1] == ("ACCEPTED", None)


def test_panne_du_journal_ne_change_pas_le_refus(
    client: TestClient, w: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> Any:
        raise RuntimeError("base de trace indisponible")

    monkeypatch.setattr("app.ingestion.journal.new_detached_session", broken)
    refused = _send(client, w.reporter, str(uuid.uuid4()), _body(w.t.sites["S2"], _ago(hours=1)))
    assert refused.status_code == 422 and refused.json()["code"] == "REFERENCE_NOT_FOUND"
    assert _journal(w.t.tenant_id) == []


def test_inspection_rejouee_journalisee(client: TestClient, w: World) -> None:
    code = f"P1109-{uuid.uuid4().hex[:6]}".upper()
    created_template = client.post(
        f"{API}/hse/checklist-templates",
        headers=w.hse.headers,
        json={"code": code, "name": f"Checklist {code}", "target_type": "WORK_AREA", "items": ITEMS},
    )
    assert created_template.status_code == 201, created_template.text
    template = created_template.json()
    body = {
        "site_id": str(w.t.sites["S1"]),
        "hse_checklist_template_id": template["hse_checklist_template_id"],
        "area_note": "Zone de chargement nord (fictive)",
        "performed_at": _ago(hours=1).isoformat(),
        "answers": [{"item_key": i["key"], "result": "COMPLIANT"} for i in template["items"]],
    }
    key = str(uuid.uuid4())
    headers = {**w.hse.headers, "Idempotency-Key": key}
    created = client.post(f"{API}/hse/inspections", headers=headers, json=body)
    assert created.status_code == 201, created.text
    assert client.post(f"{API}/hse/inspections", headers=headers, json=body).status_code == 201
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code, r.target_table, r.contract_id) for r in rows] == [
        ("ACCEPTED", None, "hse_inspection", "field-hse-inspection"),
        ("DUPLICATE", "DUPLICATE_KEY", "hse_inspection", "field-hse-inspection"),
    ]
    assert rows[0].target_id == uuid.UUID(created.json()["hse_inspection_id"])


def test_releve_de_compteur_tardif_et_futur(client: TestClient, w: World) -> None:
    categories = client.get(f"{API}/vehicle-categories", headers=w.t.admin.headers).json()
    truck = next(c["vehicle_category_id"] for c in categories if c["code"] == "RIGID_DUMP_TRUCK")

    def vehicle(number: str) -> str:
        created = client.post(
            f"{API}/vehicles",
            headers=w.t.admin.headers,
            json={"site_id": str(w.t.sites["S1"]), "vehicle_category_id": truck, "fleet_number": number},
        )
        assert created.status_code == 201, created.text
        return str(created.json()["vehicle_id"])

    first, second = vehicle("P1109-1"), vehicle("P1109-2")

    def reading(vehicle: str, at: datetime, value: float) -> httpx.Response:
        return client.post(
            f"{API}/vehicles/{vehicle}/meter-readings",
            headers={**w.reporter.headers, "Idempotency-Key": str(uuid.uuid4())},
            json={"meter_kind": "ODOMETER_KM", "value": value, "read_at": at.isoformat()},
        )

    recent, older = _ago(hours=1), _ago(hours=6)
    created = reading(first, recent, 1000)
    assert created.status_code == 201, created.text
    # Autre engin, même site : relevé plus ancien que le repère de la saisie, accepté et marqué tardif.
    assert reading(second, older, 500).status_code == 201
    future = reading(first, datetime.now(UTC) + timedelta(hours=2), 1100)
    assert future.status_code == 422, future.text
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code, r.target_table, r.late) for r in rows] == [
        ("ACCEPTED", None, "vehicle_meter_reading", False),
        ("ACCEPTED", None, "vehicle_meter_reading", True),
        ("QUARANTINED", "EVENT_TIME_FUTURE", None, None),
    ]
    assert rows[1].watermark_at == recent and rows[1].source_recorded_at == older
    assert rows[0].site_id == rows[1].site_id == w.t.sites["S1"]
    # Le corps du relevé ne porte pas de site : un refus n'en a pas.
    assert rows[2].site_id is None and rows[0].contract_id == "field-vehicle-meter-reading"


def test_classement_des_refus() -> None:
    now = datetime.now(UTC)
    later = now + timedelta(minutes=30)

    def c(code: str, details: Any = None, at: datetime | None = None) -> tuple[str, str]:
        return classify(
            AppError(code, details=details), event_at=at, event_field="occurred_at", received_at=now
        )

    in_future = [{"field": "occurred_at", "type": "in_future"}]
    assert c("VALIDATION_ERROR", in_future, later) == ("QUARANTINED", "EVENT_TIME_FUTURE")
    # Horodatage futur mais refus portant sur un autre champ : refus ordinaire, pas de quarantaine.
    assert c("VALIDATION_ERROR", [{"field": "vehicle_id"}], later) == ("REJECTED", "VALIDATION_FAILED")
    assert c("VALIDATION_ERROR", in_future, now - timedelta(minutes=1)) == ("REJECTED", "VALIDATION_FAILED")
    assert c("REFERENCE_NOT_FOUND") == ("REJECTED", "REFERENCE_NOT_FOUND")
    assert c("NOT_FOUND") == ("REJECTED", "REFERENCE_NOT_FOUND")
    assert c("CONFLICT") == ("REJECTED", "BUSINESS_CONFLICT")
    assert c("IDEMPOTENCY_IN_PROGRESS") == ("REJECTED", "IDEMPOTENCY_IN_PROGRESS")
    assert c("IDEMPOTENCY_KEY_REUSED") == ("REJECTED", "IDEMPOTENCY_KEY_REUSED")


# --- Isolation ---------------------------------------------------------------------------------------------


def test_isolation_et_ajout_seul(client: TestClient, w: World) -> None:
    assert (
        _send(client, w.reporter, str(uuid.uuid4()), _body(w.t.sites["S1"], _ago(hours=1))).status_code == 201
    )
    # Même clé, autre société : sa propre ligne, jamais celle de la première.
    key = str(uuid.uuid4())
    assert _send(client, w.other_hse, key, _body(w.other.sites["S1"], _ago(hours=1))).status_code == 201
    mine, theirs = _journal(w.t.tenant_id), _journal(w.other.tenant_id)
    assert len(mine) == 1 and len(theirs) == 1
    assert theirs[0].site_id == w.other.sites["S1"]
    day = datetime.now(UTC).date()
    with new_session() as db:
        report = field_report_tenant(db, w.other.tenant_id, start=day, end=day)
    assert {r.site_id for r in report} == {w.other.sites["S1"]}
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(w.other.tenant_id)})
            target = mine[0].target_id
            # La fonction de site ne voit pas la ligne métier d'une autre société.
            assert (
                conn.scalar(text("SELECT app.field_replay_target_site('hse_incident', :i)"), {"i": target})
                is None
            )
            assert conn.execute(text("SELECT * FROM app.field_replay_gaps(:d, :d)"), {"d": day}).all() == []
            with rejected(conn, "42501"):
                conn.execute(
                    text(
                        "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id,"
                        " contract_version, received_at, status, reason_code, dedup_key, payload_digest)"
                        " VALUES (:t, 'FIELD_REPLAY', 'HTTP', 'field-hse-incident', 1, now(), 'REJECTED',"
                        " 'VALIDATION_FAILED', :k, :d)"
                    ),
                    {"t": w.t.tenant_id, "k": "k:" + "0" * 64, "d": "a" * 64},
                )
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(w.t.tenant_id)})
            with rejected(conn, "42501"):
                conn.execute(text("UPDATE ingestion_journal SET late = true WHERE flow = 'FIELD_REPLAY'"))
            with rejected(conn, "42501"):
                conn.execute(text("DELETE FROM ingestion_journal WHERE flow = 'FIELD_REPLAY'"))
            # Contraintes : appareil interdit, clé non pseudonyme refusée, tardif incohérent refusé.
            base = (
                "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id, contract_version,"
                " received_at, status, reason_code, dedup_key, payload_digest, device_ref)"
                " VALUES (:t, 'FIELD_REPLAY', 'HTTP', 'field-hse-incident', 1, now(), 'REJECTED',"
                " 'VALIDATION_FAILED', :k, :d, :dev)"
            )
            for key_value, device in ((str(uuid.uuid4()), None), ("k:" + "0" * 64, "telephone-1")):
                with rejected(conn, "23514"):
                    conn.execute(
                        text(base), {"t": w.t.tenant_id, "k": key_value, "d": "a" * 64, "dev": device}
                    )
            with rejected(conn, "23514"):
                conn.execute(
                    text(
                        "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id,"
                        " contract_version, received_at, status, reason_code, dedup_key, payload_digest,"
                        " late)"
                        " VALUES (:t, 'GPS_TRACKER', 'HTTP', 'minefleet-json-v1', 1, now(), 'REJECTED',"
                        " 'CONTRACT_INVALID', NULL, :d, true)"
                    ),
                    {"t": w.t.tenant_id, "d": "a" * 64},
                )
            conn.rollback()
    finally:
        engine.dispose()


# --- Réconciliation, écarts, rattrapage --------------------------------------------------------------------


def test_reconciliation_ecarts_et_rattrapage_idempotent(
    client: TestClient, w: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s1 = w.t.sites["S1"]
    for hours in (1, 2):
        assert _send(client, w.reporter, str(uuid.uuid4()), _body(s1, _ago(hours=hours))).status_code == 201
    # Une saisie créée sous une clé sans trace d'acceptation (panne simulée du crochet de journal).
    with monkeypatch.context() as patched:
        patched.setattr(field_replay.FieldReplay, "_complete", lambda *_args: None)
        lost = _send(client, w.reporter, str(uuid.uuid4()), _body(s1, _ago(hours=3)))
    assert lost.status_code == 201
    lost_id = uuid.UUID(lost.json()["hse_incident_id"])
    tenant, day = w.t.tenant_id, datetime.now(UTC).date()
    # Une acceptation journalisée dont la ligne métier n'existe pas.
    ghost = uuid.uuid4()
    with new_session() as db:
        set_tenant_context(db, tenant)
        db.execute(
            text(
                "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, contract_id,"
                " contract_version, received_at, status, dedup_key, payload_digest, target_table, target_id)"
                " VALUES (:t, :s, 'FIELD_REPLAY', 'BACKFILL', 'field-hse-incident', 1, now(), 'ACCEPTED',"
                " :k, :d, 'hse_incident', :g)"
            ),
            {"t": tenant, "s": s1, "k": "k:" + "1" * 64, "d": "c" * 64, "g": ghost},
        )
        db.commit()
    with new_session() as db:
        set_tenant_context(db, tenant)
        rows = [r.as_json() for r in reconcile(db, start=day, end=day)]
    assert rows == [
        {
            "day": day.isoformat(),
            "flow": "FIELD_REPLAY",
            "site_id": str(s1),
            "accepted": 3,
            "duplicate": 0,
            "rejected": 0,
            "quarantined": 0,
            "target_rows": 3,
            "accepted_missing_in_target": 1,
            "target_rows_without_journal": 1,
        }
    ]
    with new_session() as db:
        gaps = [
            r.as_json()
            for r in field_report_tenant(db, tenant, start=day, end=day)
            if r.as_json()["kind"] == "gap"
        ]
    assert [(g["gap"], g["target_id"]) for g in gaps] == [
        ("ACCEPTED_MISSING_IN_TARGET", str(ghost)),
        ("TARGET_WITHOUT_JOURNAL", str(lost_id)),
    ]
    # Rattrapage à blanc : compte, n'écrit rien.
    dry = backfill_tenant(tenant, start=day, end=day, apply=False)
    assert (dry.missing, dry.inserted, dry.target_missing) == (1, 0, 0)
    assert len(_journal(tenant)) == 3
    # Rattrapage réel, puis relancé : une seule insertion, aucune donnée métier recréée.
    applied = backfill_tenant(tenant, start=day, end=day, apply=True)
    assert (applied.missing, applied.inserted) == (1, 1)
    assert backfill_tenant(tenant, start=day, end=day, apply=True).inserted == 0
    backfilled = [r for r in _journal(tenant) if r.target_id == lost_id]
    assert [(r.channel, r.status, r.source_recorded_at, r.late) for r in backfilled] == [
        ("BACKFILL", "ACCEPTED", None, None)
    ]
    assert backfilled[0].dedup_key.startswith("k:") and backfilled[0].site_id == s1
    with new_session() as db:
        set_tenant_context(db, tenant)
        (after,) = reconcile(db, start=day, end=day)
    assert (after.accepted, after.target_rows, after.target_rows_without_journal) == (4, 3, 0)
    assert after.accepted_missing_in_target == 1
    # Commandes : écarts en JSON, rattrapage à blanc puis réel.
    from app.cli import main

    period = ["--tenant-id", str(tenant), "--from", str(day), "--to", str(day)]
    capsys.readouterr()
    assert main(["ingestion-field-gaps", *period]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    assert [line["gap"] for line in lines if line["kind"] == "gap"] == ["ACCEPTED_MISSING_IN_TARGET"]
    assert main(["ingestion-field-backfill", *period]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "mode": "dry-run",
        "journal_missing": 0,
        "inserted": 0,
        "keyed_rows_without_target": 0,
    }
    assert main(["ingestion-field-backfill", *period[:-1], str(day - timedelta(days=1))]) == 2


# --- Migration ---------------------------------------------------------------------------------------------


def test_migration_aller_retour(client: TestClient, w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    previous = ScriptDirectory.from_config(_alembic_config()).get_revision("0119").down_revision
    assert isinstance(previous, str)
    assert (
        _send(client, w.reporter, str(uuid.uuid4()), _body(w.t.sites["S1"], _ago(hours=1))).status_code == 201
    )
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), previous)
    assert len(_journal(w.t.tenant_id)) == 1
    command.downgrade(_alembic_config(), previous)
    owner = _owner()
    try:
        with owner.connect() as conn:
            columns = set(
                conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_schema = 'public' AND table_name = 'ingestion_journal'"
                    )
                ).scalars()
            )
            assert not columns & {"late", "watermark_at"}
            for signature in (
                "app.field_replay_gaps(date, date)",
                "app.field_replay_keyed_rows(timestamptz, timestamptz)",
                "app.field_replay_target_site(text, uuid)",
            ):
                assert conn.scalar(text("SELECT to_regprocedure(:s)"), {"s": signature}) is None
            body = conn.scalar(
                text(
                    "SELECT prosrc FROM pg_proc"
                    " WHERE oid = to_regprocedure('app.ingestion_reconciliation(date, date)')"
                )
            )
            assert body is not None and "FIELD_REPLAY" not in body
            # Trigger d'ajout seul et RLS forcée rétablis après la suppression des lignes du flux.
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
    # Le journal repart vide pour ce flux et l'ingestion continue de l'alimenter.
    command.upgrade(_alembic_config(), "head")
    assert _journal(w.t.tenant_id) == []
    assert (
        _send(client, w.reporter, str(uuid.uuid4()), _body(w.t.sites["S1"], _ago(hours=1))).status_code == 201
    )
    assert _issues(w.t.tenant_id) == [("ACCEPTED", None)]
