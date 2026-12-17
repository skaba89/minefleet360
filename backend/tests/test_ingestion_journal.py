"""Journal d'ingestion machine (FINAL99 P9-05, migration 0113) sur PostgreSQL réel.

Chaque issue passe par la vraie API (traceur GPS, passerelle TPMS) : les codes HTTP sont ceux d'avant le
journal, et chaque message authentifié laisse exactement une ligne. Puis : isolation par société, ajout seul
(rôle applicatif et propriétaire), réconciliation lecture seule, commande CLI, aller-retour de migration.
Équipements, positions et mesures fictifs.
"""

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.ingestion.cli import reconcile_tenant
from app.ingestion.reconciliation import reconcile
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_gps_simulateur_degrades import _compte_positions, _envoi, _tracker
from tests.test_iot_registry import rejected
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_iot_telemetry_http import World as IotWorld
from tests.test_iot_telemetry_http import _body, _send, enabled, world  # noqa: F401

_COLUMNS = (
    "flow, channel, status, reason_code, site_id, source_ref, device_ref, contract_id, contract_version,"
    " source_recorded_at, received_at, dedup_key, payload_digest, target_table, target_id"
)


def _journal(tenant_id: uuid.UUID, flow: str | None = None) -> list[Any]:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return list(
            db.execute(
                text(
                    f"SELECT {_COLUMNS} FROM ingestion_journal"  # noqa: S608
                    " WHERE (CAST(:f AS text) IS NULL OR flow = :f) ORDER BY created_at, ingestion_journal_id"
                ),
                {"f": flow},
            ).all()
        )


def _issues(tenant_id: uuid.UUID) -> list[tuple[str, str | None]]:
    return [(r.status, r.reason_code) for r in _journal(tenant_id)]


def _forge(token: str) -> str:
    """Même société et même identifiant, secret faux : refusé à l'authentification."""
    prefix, _, secret = token.rpartition(".")
    return f"{prefix}.{secret[1:]}{'A' if secret[0] != 'A' else 'B'}"


def _owner() -> Any:
    return create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)


# --- GPS traceur -------------------------------------------------------------------------------------------


def test_gps_acceptation_journalisee_dans_la_meme_transaction(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    at = datetime.now(UTC) + timedelta(seconds=1)
    assert _envoi(client, token, device, 1, at) == 204
    (row,) = _journal(w.t.tenant_id)
    assert (row.flow, row.channel, row.status, row.reason_code) == ("GPS_TRACKER", "HTTP", "ACCEPTED", None)
    assert (row.contract_id, row.contract_version) == ("minefleet-json-v1", 1)
    assert row.site_id == w.t.sites["S1"]
    assert row.device_ref == device
    assert row.dedup_key == "seq:1"
    assert row.source_recorded_at == at
    assert row.received_at >= row.source_recorded_at - timedelta(minutes=2)
    assert len(row.payload_digest) == 64
    assert row.target_table == "fleet_gps_position"
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        position = db.execute(
            text("SELECT gps_position_id, received_at FROM fleet_gps_position WHERE device_id = :d"),
            {"d": device},
        ).one()
    assert row.target_id == position.gps_position_id
    assert row.received_at == position.received_at


def test_gps_doublons_hors_ordre_et_conflit(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2)) == 204
    # Rejeu identique : 409 comme avant, noté doublon.
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2)) == 409
    # Même séquence, autre contenu : refus noté comme conflit de déduplication.
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2), latitude=9.6) == 409
    # Séquence inférieure jamais acceptée : hors ordre.
    assert _envoi(client, token, device, 1, depart + timedelta(seconds=1)) == 409
    # Séquence nouvelle mais instant déjà stocké : doublon par (appareil, instant).
    assert _envoi(client, token, device, 3, depart + timedelta(seconds=2)) == 409
    assert _compte_positions(w.t.tenant_id) == 1
    assert _issues(w.t.tenant_id) == [
        ("ACCEPTED", None),
        ("DUPLICATE", "DUPLICATE_SEQUENCE"),
        ("REJECTED", "DUPLICATE_CONFLICT"),
        ("REJECTED", "SEQUENCE_OUT_OF_ORDER"),
        ("DUPLICATE", "DUPLICATE_DEVICE_TIME"),
    ]
    rows = _journal(w.t.tenant_id)
    # Même empreinte pour le rejeu identique, différente pour le contenu divergent.
    assert rows[0].payload_digest == rows[1].payload_digest != rows[2].payload_digest
    assert all(r.target_id is None for r in rows[1:])
    # La séquence suivante reste acceptée : le journal ne change pas l'anti-rejeu.
    assert _envoi(client, token, device, 4, depart + timedelta(seconds=4)) == 204


def test_gps_refus_contrat_temps_et_identite(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    now = datetime.now(UTC)
    assert _envoi(client, token, device, 1, now + timedelta(seconds=1), latitude=95.0) == 422
    assert _envoi(client, token, device, 2, now - timedelta(hours=25)) == 409
    assert _envoi(client, token, device, 3, now - timedelta(hours=1)) == 409
    assert _envoi(client, token, device, 4, now + timedelta(seconds=1), device_id="autre-" + device) == 401
    assert _compte_positions(w.t.tenant_id) == 0
    assert _issues(w.t.tenant_id) == [
        ("REJECTED", "CONTRACT_INVALID"),
        ("REJECTED", "TIMESTAMP_TOO_OLD"),
        ("REJECTED", "BEFORE_BINDING_ACTIVATION"),
        ("REJECTED", "DEVICE_MISMATCH"),
    ]
    rows = _journal(w.t.tenant_id)
    # Message indécodable : ni clé ni horodatage source ; l'appareil est celui de la liaison, jamais le corps.
    assert (rows[0].dedup_key, rows[0].source_recorded_at) == (None, None)
    assert {r.device_ref for r in rows} == {device}


def test_gps_quarantaine_liee_a_sa_ligne(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    futur = datetime.now(UTC) + timedelta(minutes=5)
    assert _envoi(client, token, device, 1, futur) == 409
    assert _envoi(client, token, device, 1, futur) == 409
    rows = _journal(w.t.tenant_id)
    assert [(r.status, r.reason_code, r.target_table) for r in rows] == [
        ("QUARANTINED", "TIMESTAMP_FUTURE", "fleet_gps_quarantined_position")
    ] * 2
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        quarantine_id = db.execute(
            text("SELECT gps_quarantine_id FROM fleet_gps_quarantined_position")
        ).scalar_one()
    assert {r.target_id for r in rows} == {quarantine_id}


def test_refus_avant_authentification_sans_trace(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    assert _envoi(client, _forge(token), device, 1, datetime.now(UTC) + timedelta(seconds=1)) == 401
    assert _journal(w.t.tenant_id) == []


def test_echec_du_journal_ne_change_pas_la_reponse(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)

    def panne() -> None:
        raise RuntimeError("valeur 9.51 sensible")

    monkeypatch.setattr("app.ingestion.journal.new_detached_session", panne)
    with caplog.at_level(logging.ERROR, logger="minefleet.ingest"):
        assert _envoi(client, token, device, 1, datetime.now(UTC) - timedelta(hours=1)) == 409
    (trace,) = [r for r in caplog.records if r.name == "minefleet.ingest"]
    assert trace.getMessage() == "ingestion_journal_write_failed"
    assert (trace.reason_code, trace.error_type) == ("BEFORE_BINDING_ACTIVATION", "RuntimeError")
    assert "sensible" not in caplog.text
    assert _journal(w.t.tenant_id) == []
    # L'acceptation n'utilise pas la session détachée : elle reste journalisée avec la position.
    assert _envoi(client, token, device, 2, datetime.now(UTC) + timedelta(seconds=1)) == 204
    assert _issues(w.t.tenant_id) == [("ACCEPTED", None)]


# --- TPMS --------------------------------------------------------------------------------------------------


def test_tpms_chaque_issue_journalisee(client: TestClient, world: IotWorld) -> None:  # noqa: F811
    tenant = world.tenant.tenant_id
    first = _send(client, world.token, _body("evt-1"))
    assert first.status_code == 200 and first.json()["status"] == "ACCEPTED"
    # Rejeu exact : même corps que le premier envoi.
    replay = client.post(
        f"{API}/iot/telemetry/tpms",
        headers={"Authorization": f"Bearer {world.token}", "Content-Type": "application/json"},
        content=first.request.content,
    )
    assert replay.status_code == 200 and replay.json()["status"] == "REPLAYED"
    assert _send(client, world.token, _body("evt-1", pressure=900)).status_code == 409
    assert _send(client, world.token, {"sensor_external_id": "GW1-AV-G"}).status_code == 422
    assert _send(client, world.token, _body("evt-2", sensor_external_id="INCONNU")).status_code == 404
    stale = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    assert _send(client, world.token, _body("evt-3", measured_at=stale)).status_code == 422
    rows = _journal(tenant, "IOT_TPMS")
    assert [(r.status, r.reason_code) for r in rows] == [
        ("ACCEPTED", None),
        ("DUPLICATE", "DUPLICATE_EVENT"),
        ("REJECTED", "DUPLICATE_CONFLICT"),
        ("REJECTED", "CONTRACT_INVALID"),
        ("REJECTED", "SENSOR_UNKNOWN"),
        ("REJECTED", "TIMESTAMP_OUT_OF_WINDOW"),
    ]
    accepted, duplicate, conflict = rows[0], rows[1], rows[2]
    measurement_id = uuid.UUID(first.json()["measurement_id"])
    assert accepted.target_id == duplicate.target_id == conflict.target_id == measurement_id
    assert accepted.payload_digest == duplicate.payload_digest != conflict.payload_digest
    assert (accepted.contract_id, accepted.dedup_key, accepted.device_ref) == (
        "tpms-message",
        "GW1-AV-G#evt-1",
        "GW1-AV-G",
    )
    assert accepted.source_ref == uuid.UUID(world.gateway_id)
    with new_session() as db:
        set_tenant_context(db, tenant)
        digest = db.scalar(
            text("SELECT digest FROM iot_wheel_measurement WHERE measurement_id = :m"), {"m": measurement_id}
        )
    # Même empreinte que la mesure stockée : la déduplication du journal suit celle de la table.
    assert accepted.payload_digest == digest


def test_tpms_jeton_invalide_sans_trace(client: TestClient, world: IotWorld) -> None:  # noqa: F811
    assert _send(client, _forge(world.token), _body()).status_code == 401
    assert _journal(world.tenant.tenant_id) == []


# --- Isolation, ajout seul ---------------------------------------------------------------------------------


def test_isolation_et_ajout_seul(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    assert _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(seconds=1)) == 204
    other = api.tenant()
    assert len(_journal(w.t.tenant_id)) == 1
    assert _journal(other.tenant_id) == []
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(other.tenant_id)})
            assert conn.scalar(text("SELECT count(*) FROM ingestion_journal")) == 0
            insert = text(
                "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id, contract_version,"
                " received_at, status, reason_code, payload_digest)"
                " VALUES (:t, 'GPS_TRACKER', 'HTTP', 'minefleet-json-v1', 1, now(), 'REJECTED',"
                " 'CONTRACT_INVALID', :d)"
            )
            # Écriture pour une autre société : refusée par la RLS.
            with rejected(conn, "42501"):
                conn.execute(insert, {"t": w.t.tenant_id, "d": "a" * 64})
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(w.t.tenant_id)})
            # Le rôle applicatif n'a ni UPDATE ni DELETE, même sur sa société.
            with rejected(conn, "42501"):
                conn.execute(text("UPDATE ingestion_journal SET status = 'REJECTED'"))
            with rejected(conn, "42501"):
                conn.execute(text("DELETE FROM ingestion_journal"))
            with rejected(conn, "42501"):
                conn.execute(text("TRUNCATE ingestion_journal"))
            # Contraintes d'issue : acceptation sans ligne produite ou refus sans motif.
            with rejected(conn, "23514"):
                conn.execute(
                    text(
                        "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id,"
                        " contract_version, received_at, status, payload_digest)"
                        " VALUES (:t, 'IOT_TPMS', 'HTTP', 'tpms-message', 1, now(), 'ACCEPTED', :d)"
                    ),
                    {"t": w.t.tenant_id, "d": "a" * 64},
                )
            with rejected(conn, "23514"):
                conn.execute(
                    text(
                        "INSERT INTO ingestion_journal (tenant_id, flow, channel, contract_id,"
                        " contract_version, received_at, status, payload_digest)"
                        " VALUES (:t, 'IOT_TPMS', 'HTTP', 'tpms-message', 1, now(), 'REJECTED', :d)"
                    ),
                    {"t": w.t.tenant_id, "d": "a" * 64},
                )
            conn.rollback()
    finally:
        engine.dispose()
    # Même le propriétaire (RLS levée dans une transaction annulée) bute sur le trigger d'ajout seul.
    owner = _owner()
    try:
        with owner.connect() as conn:
            conn.execute(text("ALTER TABLE ingestion_journal NO FORCE ROW LEVEL SECURITY"))
            assert (
                conn.scalar(
                    text("SELECT count(*) FROM ingestion_journal WHERE tenant_id = :t"), {"t": w.t.tenant_id}
                )
                == 1
            )
            with rejected(conn, "MF001"):
                conn.execute(
                    text("UPDATE ingestion_journal SET status = status WHERE tenant_id = :t"),
                    {"t": w.t.tenant_id},
                )
            with rejected(conn, "MF001"):
                conn.execute(text("DELETE FROM ingestion_journal WHERE tenant_id = :t"), {"t": w.t.tenant_id})
            conn.rollback()
    finally:
        owner.dispose()


def test_mesure_tpms_en_ajout_seul_meme_pour_le_proprietaire(client: TestClient, world: IotWorld) -> None:  # noqa: F811
    assert _send(client, world.token, _body("evt-ao")).status_code == 200
    owner = _owner()
    try:
        with owner.connect() as conn:
            conn.execute(text("ALTER TABLE iot_wheel_measurement NO FORCE ROW LEVEL SECURITY"))
            where = {"t": world.tenant.tenant_id}
            assert (
                conn.scalar(text("SELECT count(*) FROM iot_wheel_measurement WHERE tenant_id = :t"), where)
                == 1
            )
            with rejected(conn, "MF001"):
                conn.execute(
                    text("UPDATE iot_wheel_measurement SET pressure_kpa = 900 WHERE tenant_id = :t"), where
                )
            with rejected(conn, "MF001"):
                conn.execute(text("DELETE FROM iot_wheel_measurement WHERE tenant_id = :t"), where)
            conn.rollback()
    finally:
        owner.dispose()


# --- Réconciliation ----------------------------------------------------------------------------------------


def _insert_position_without_journal(
    conn: Connection, tenant: uuid.UUID, site: uuid.UUID, vehicle: str
) -> None:
    conn.execute(
        text(
            "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, longitude,"
            " recorded_at, received_at) VALUES (:t, :v, :s, 'hors-journal', 9.5, -13.7, now(), now())"
        ),
        {"t": tenant, "v": vehicle, "s": site},
    )


def test_reconciliation_par_jour_source_et_ecarts(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    depart = datetime.now(UTC)
    assert _envoi(client, token, device, 1, depart + timedelta(seconds=1)) == 204
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2)) == 204
    assert _envoi(client, token, device, 2, depart + timedelta(seconds=2)) == 409
    assert _envoi(client, token, device, 3, depart - timedelta(hours=1)) == 409
    assert _envoi(client, token, device, 4, depart + timedelta(minutes=5)) == 409
    tenant, site = w.t.tenant_id, w.t.sites["S1"]
    day = datetime.now(UTC).date()
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": str(tenant)})
            # Une position écrite hors du chemin journalisé, une acceptation dont la ligne cible manque.
            _insert_position_without_journal(conn, tenant, site, vehicle)
            conn.execute(
                text(
                    "INSERT INTO ingestion_journal (tenant_id, site_id, flow, channel, contract_id,"
                    " contract_version, received_at, status, payload_digest, target_table, target_id)"
                    " VALUES (:t, :s, 'GPS_TRACKER', 'HTTP', 'minefleet-json-v1', 1, now(), 'ACCEPTED', :d,"
                    " 'fleet_gps_position', gen_random_uuid())"
                ),
                {"t": tenant, "s": site, "d": "b" * 64},
            )
            conn.commit()
    finally:
        engine.dispose()
    with new_session() as db:
        set_tenant_context(db, tenant)
        rows = reconcile(db, start=day - timedelta(days=1), end=day)
    assert [r.as_json() for r in rows] == [
        {
            "day": day.isoformat(),
            "flow": "GPS_TRACKER",
            "site_id": str(site),
            "accepted": 3,
            "duplicate": 1,
            "rejected": 1,
            "quarantined": 1,
            "target_rows": 3,
            "accepted_missing_in_target": 1,
            "target_rows_without_journal": 1,
        }
    ]
    # Une autre société ne voit rien ; sans contexte société, aucune ligne.
    other = api.tenant()
    with new_session() as db:
        assert reconcile_tenant(db, other.tenant_id, start=day, end=day) == []
    with new_session() as db:
        assert db.execute(text("SELECT * FROM app.ingestion_reconciliation(:d, :d)"), {"d": day}).all() == []
    with new_session() as db:
        set_tenant_context(db, tenant)
        with pytest.raises(ValueError, match="31 jours"):
            reconcile(db, start=day - timedelta(days=31), end=day)
        with pytest.raises(DBAPIError) as error:
            db.execute(
                text("SELECT * FROM app.ingestion_reconciliation(:a, :b)"),
                {"a": day, "b": day - timedelta(days=1)},
            ).all()
        assert getattr(error.value.orig, "sqlstate", None) == "22023"


def test_reconciliation_en_lecture_seule_et_cli(
    client: TestClient,
    world: IotWorld,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _send(client, world.token, _body("evt-cli")).status_code == 200
    assert _send(client, world.token, _body("evt-cli", pressure=900)).status_code == 409
    day = datetime.now(UTC).date()
    with new_session() as db:
        set_tenant_context(db, world.tenant.tenant_id)
        db.execute(text("SET TRANSACTION READ ONLY"))
        rows = reconcile(db, start=day, end=day)
        assert db.execute(text("SELECT pg_current_xact_id_if_assigned()")).scalar() is None
        db.rollback()
    (row,) = rows
    assert (row.flow, row.accepted, row.rejected, row.target_rows) == ("IOT_TPMS", 1, 1, 1)
    assert (row.accepted_missing_in_target, row.target_rows_without_journal) == (0, 0)
    args = [
        "ingestion-reconcile",
        "--tenant-id",
        str(world.tenant.tenant_id),
        "--from",
        str(day),
        "--to",
        str(day),
    ]
    from app.cli import main

    capsys.readouterr()
    assert main(args) == 0
    (line,) = capsys.readouterr().out.strip().splitlines()
    assert json.loads(line) == row.as_json()
    assert main([*args[:-1], str(day - timedelta(days=1))]) == 2


# --- Migration ---------------------------------------------------------------------------------------------


def test_migration_aller_retour(client: TestClient, w: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    assert _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(seconds=1)) == 204
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0112")
    assert len(_journal(w.t.tenant_id)) == 1
    command.downgrade(_alembic_config(), "0112")
    owner = _owner()
    try:
        with owner.connect() as conn:
            assert conn.scalar(text("SELECT to_regclass('public.ingestion_journal')")) is None
            assert (
                conn.scalar(text("SELECT to_regprocedure('app.ingestion_reconciliation(date, date)')"))
                is None
            )
            assert (
                conn.scalar(
                    text(
                        "SELECT count(*) FROM pg_trigger"
                        " WHERE tgname = 'tg_iot_wheel_measurement_append_only'"
                    )
                )
                == 0
            )
    finally:
        owner.dispose()
    command.upgrade(_alembic_config(), "head")
    # Les positions survivent ; le journal repart vide et l'ingestion continue de l'alimenter.
    assert _compte_positions(w.t.tenant_id) == 1
    assert _journal(w.t.tenant_id) == []
    assert _envoi(client, token, device, 2, datetime.now(UTC) + timedelta(seconds=2)) == 204
    assert _issues(w.t.tenant_id) == [("ACCEPTED", None)]
