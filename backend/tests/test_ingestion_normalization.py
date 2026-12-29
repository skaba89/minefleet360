"""Normalisation incrémentale (FINAL99 P9-06, migration 0115) sur PostgreSQL réel.

Idempotence, événements tardifs et hors ordre, reprise après échec au milieu, verrou contre deux exécutions
simultanées, exécution à blanc, isolation inter-sociétés, réconciliation source ↔ normalisé, commande CLI,
purge en cascade et aller-retour de migration. Positions et pesées fictives.
"""

import json
import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import get_engine, new_session
from app.core.tenancy import set_tenant_context
from app.ingestion import normalization
from app.ingestion.cli import normalize_tenant as normalize
from app.ingestion.cli import reconcile_normalization_tenant
from app.ingestion.normalization import RULE_VERSIONS, gps_chain, try_lock, unlock
from app.ingestion.reconciliation import reconcile_normalization
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_weighing import _loaded_mission, _ticket, _weighbridge

GPS_COLUMNS = (
    "gps_position_id, vehicle_id, site_id, source, recorded_at, received_at, delay_s, quality,"
    " arrived_out_of_order, prev_retained_position_id, segment_s, segment_m, gap_before, rule_version,"
    " normalized_at"
)
LAT, LON = 9.5, -13.7
STEP = 0.0009  # environ 100 m vers le nord


def _later() -> datetime:
    """Instant de référence du traitement : l'horizon (− 2 min) couvre tout ce qui vient d'être écrit."""
    return datetime.now(UTC) + timedelta(minutes=10)


def _owner() -> Any:
    return create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)


def _points(
    tenant: uuid.UUID,
    site: uuid.UUID,
    vehicle: str,
    points: list[tuple[datetime, datetime, float, float | None]],
) -> list[uuid.UUID]:
    """Positions fictives (enregistrement, réception, latitude, précision), écrites sous le rôle
    applicatif."""
    ids: list[uuid.UUID] = []
    with new_session() as db:
        set_tenant_context(db, tenant)
        for recorded, received, lat, accuracy in points:
            ids.append(
                db.execute(
                    text(
                        "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude,"
                        " longitude, accuracy_m, recorded_at, received_at) VALUES (:t, :v, :s, :d, :la, :lo,"
                        " :a,"
                        " :rec, :rcv) RETURNING gps_position_id"
                    ),
                    {
                        "t": tenant,
                        "v": vehicle,
                        "s": site,
                        "d": f"norm-{vehicle[:8]}",
                        "la": lat,
                        "lo": LON,
                        "a": accuracy,
                        "rec": recorded,
                        "rcv": received,
                    },
                ).scalar_one()
            )
        db.commit()
    return ids


def _track(
    base: datetime, received: datetime, n: int, *, every: int = 30
) -> list[tuple[datetime, datetime, float, float | None]]:
    return [(base + timedelta(seconds=every * i), received, LAT + STEP * i, 5.0) for i in range(n)]


def _gps(tenant: uuid.UUID) -> list[Any]:
    with new_session() as db:
        set_tenant_context(db, tenant)
        return list(
            db.execute(
                text(
                    f"SELECT {GPS_COLUMNS} FROM gps_position_normalized ORDER BY recorded_at, gps_position_id"  # noqa: S608
                )
            ).all()
        )


def _mark(tenant: uuid.UUID, flow: str = "GPS_POSITION") -> Any:
    with new_session() as db:
        set_tenant_context(db, tenant)
        return db.execute(
            text("SELECT * FROM normalization_watermark WHERE flow = :f"), {"f": flow}
        ).one_or_none()


def _setup(client: TestClient, w: World) -> tuple[uuid.UUID, uuid.UUID, str]:  # noqa: F811
    return w.t.tenant_id, w.t.sites["S1"], _vehicle(client, w)


# --- GPS : idempotence, chaîne, tardifs, hors ordre ---------------------------------------------------------


def test_gps_deux_executions_meme_resultat(client: TestClient, w: World) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(hours=1)
    track = _track(base, base + timedelta(minutes=5), 6)
    track[2] = (track[2][0], track[2][1], track[2][2], 500.0)  # imprécis
    track[4] = (track[4][0], track[4][1], LAT + 1.0, 5.0)  # saut invraisemblable
    ids = _points(tenant, site, vehicle, track)
    first = normalize(tenant, "GPS_POSITION", now=_later())
    assert (first.status, first.rows_read, first.rows_written, first.error_code) == ("UP_TO_DATE", 6, 6, None)
    rows = _gps(tenant)
    assert [r.gps_position_id for r in rows] == ids
    assert [r.quality for r in rows] == ["OK", "OK", "IMPRECISE", "OK", "IMPLAUSIBLE_JUMP", "OK"]
    assert rows[0].prev_retained_position_id is None and rows[0].segment_m is None
    assert rows[1].prev_retained_position_id == ids[0] and rows[1].segment_s == 30.0
    assert 95 < rows[1].segment_m < 105
    # Le point qui suit un point écarté se rattache au dernier point retenu.
    assert rows[3].prev_retained_position_id == ids[1] and rows[3].segment_s == 60.0
    assert rows[5].prev_retained_position_id == ids[3]
    assert all(r.segment_m is None for r in rows if r.quality != "OK")
    assert {r.rule_version for r in rows} == {RULE_VERSIONS["GPS_POSITION"]}
    assert rows[0].delay_s == 300 and not any(r.arrived_out_of_order for r in rows)
    mark = _mark(tenant)
    assert (mark.last_run_status, mark.cursor_id, mark.last_error_code) == ("UP_TO_DATE", max(ids), None)
    # Deuxième exécution : fenêtre relue, rien de réécrit, lignes identiques (horodatage compris).
    second = normalize(tenant, "GPS_POSITION", now=_later())
    assert (second.status, second.rows_read, second.rows_written) == ("UP_TO_DATE", 6, 0)
    assert _gps(tenant) == rows


def test_gps_point_tardif_et_hors_ordre(client: TestClient, w: World) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    now = datetime.now(UTC)
    base = now - timedelta(minutes=30)
    a, c = _points(
        tenant,
        site,
        vehicle,
        [
            (base, base + timedelta(seconds=5), LAT, 5.0),
            (base + timedelta(seconds=60), base + timedelta(seconds=65), LAT + 2 * STEP, 5.0),
        ],
    )
    assert normalize(tenant, "GPS_POSITION", now=_later()).status == "UP_TO_DATE"
    before = {r.gps_position_id: r for r in _gps(tenant)}
    assert before[c].prev_retained_position_id == a and before[c].segment_s == 60.0
    # Point intermédiaire reçu après le suivant (hors ordre) et point vieux de 20 h reçu maintenant (tardif).
    b, old = _points(
        tenant,
        site,
        vehicle,
        [(base + timedelta(seconds=30), now, LAT + STEP, 5.0), (now - timedelta(hours=20), now, LAT, 5.0)],
    )
    run = normalize(tenant, "GPS_POSITION", now=_later())
    assert run.status == "UP_TO_DATE"
    after = {r.gps_position_id: r for r in _gps(tenant)}
    assert after[b].arrived_out_of_order and after[b].prev_retained_position_id == a
    assert after[b].delay_s == 1770
    # Le point suivant, déjà normalisé, est recalculé depuis le nouveau point retenu précédent.
    assert after[c].prev_retained_position_id == b and after[c].segment_s == 30.0
    assert after[c].normalized_at > before[c].normalized_at
    # Le point tardif d'il y a 20 h précède désormais A : A s'y rattache, au-delà de 10 min (trou, sans
    # segment).
    assert after[a].prev_retained_position_id == old and after[a].gap_before and after[a].segment_s is None
    # Hors ordre : un point enregistré plus tard a été reçu plus tôt. Pas A (reçu avant B, C et le tardif).
    assert not after[a].arrived_out_of_order and not after[c].arrived_out_of_order
    assert after[old].quality == "OK" and after[old].delay_s == 72_000 and after[old].arrived_out_of_order
    # Résultat identique à un calcul complet de la chaîne de l'engin.
    with new_session() as db:
        set_tenant_context(db, tenant)
        points = db.execute(
            text(
                "SELECT gps_position_id, vehicle_id, site_id, source, latitude, longitude, accuracy_m,"
                " recorded_at,"
                " received_at FROM fleet_gps_position WHERE vehicle_id = :v ORDER BY recorded_at,"
                " gps_position_id"
            ),
            {"v": vehicle},
        ).all()
    expected = {r["id"]: (r["quality"], r["prev"], r["seg_s"], r["gap"], r["ooo"]) for r in gps_chain(points)}
    assert expected == {
        k: (v.quality, v.prev_retained_position_id, v.segment_s, v.gap_before, v.arrived_out_of_order)
        for k, v in after.items()
    }


def test_reprise_apres_echec_au_milieu_sans_double_comptage(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, site = w.t.tenant_id, w.t.sites["S1"]
    base = datetime.now(UTC) - timedelta(hours=2)
    vehicles = [_vehicle(client, w), _vehicle(client, w)]
    for n, vehicle in enumerate(vehicles):
        _points(
            tenant,
            site,
            vehicle,
            [
                (
                    base + timedelta(seconds=20 * i),
                    base + timedelta(seconds=20 * i + 2 + n),
                    LAT + STEP * i / 5,
                    5.0,
                )
                for i in range(6)
            ],
        )
    real = normalization._BATCHES["GPS_POSITION"]
    calls = {"n": 0}

    def broken(*args: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("panne simulée")
        return real(*args)

    monkeypatch.setitem(normalization._BATCHES, "GPS_POSITION", broken)
    failed = normalize(tenant, "GPS_POSITION", batch_size=4, now=_later())
    assert (failed.status, failed.error_code, failed.batches) == ("FAILED", "RuntimeError", 1)
    mark = _mark(tenant)
    assert (mark.last_run_status, mark.last_error_code) == ("FAILED", "RuntimeError")
    assert mark.cursor_at is not None  # curseur du premier lot, validé avec ses lignes
    partial = _gps(tenant)
    assert 4 <= len(partial) < 12
    monkeypatch.setitem(normalization._BATCHES, "GPS_POSITION", real)
    resumed = normalize(tenant, "GPS_POSITION", batch_size=4, now=_later())
    assert resumed.status == "UP_TO_DATE"
    rows = _gps(tenant)
    assert len(rows) == 12 and len({r.gps_position_id for r in rows}) == 12
    assert _mark(tenant).last_error_code is None
    # Même résultat qu'une chaîne calculée d'un seul tenant.
    with new_session() as db:
        set_tenant_context(db, tenant)
        for vehicle in vehicles:
            points = db.execute(
                text(
                    "SELECT gps_position_id, vehicle_id, site_id, source, latitude, longitude, accuracy_m,"
                    " recorded_at, received_at FROM fleet_gps_position WHERE vehicle_id = :v"
                    " ORDER BY recorded_at, gps_position_id"
                ),
                {"v": vehicle},
            ).all()
            got = {r.gps_position_id: r for r in rows if str(r.vehicle_id) == vehicle}
            for row in gps_chain(points):
                stored = got[row["id"]]
                assert (
                    stored.quality,
                    stored.prev_retained_position_id,
                    stored.segment_s,
                    stored.segment_m,
                ) == (row["quality"], row["prev"], row["seg_s"], row["seg_m"])


def test_verrou_contre_deux_executions_simultanees(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    _points(tenant, site, vehicle, _track(base, base, 3))
    # Verrou tenu ailleurs : arrêt immédiat, rien d'écrit, aucun curseur créé.
    with get_engine().connect() as holder:
        assert try_lock(holder, tenant, "GPS_POSITION")
        holder.commit()
        locked = normalize(tenant, "GPS_POSITION", now=_later())
        assert (locked.status, locked.rows_read) == ("LOCKED", 0)
        assert _gps(tenant) == [] and _mark(tenant) is None
        # L'autre flux de la même société n'est pas bloqué.
        assert normalize(tenant, "WEIGHING_TICKET", now=_later()).status == "UP_TO_DATE"
        unlock(holder, tenant, "GPS_POSITION")
        holder.commit()
    # Deux exécutions réellement simultanées : la seconde s'arrête pendant que la première travaille.
    real = normalization._BATCHES["GPS_POSITION"]
    inside, release = threading.Event(), threading.Event()

    def slow(*args: Any) -> Any:
        inside.set()
        assert release.wait(30)
        return real(*args)

    monkeypatch.setitem(normalization._BATCHES, "GPS_POSITION", slow)
    results: list[Any] = []
    worker = threading.Thread(target=lambda: results.append(normalize(tenant, "GPS_POSITION", now=_later())))
    worker.start()
    try:
        assert inside.wait(30)
        assert normalize(tenant, "GPS_POSITION", now=_later()).status == "LOCKED"
    finally:
        release.set()
        worker.join(60)
    assert [r.status for r in results] == ["UP_TO_DATE"]
    assert len(_gps(tenant)) == 3
    # Verrou libéré en fin d'exécution.
    monkeypatch.setitem(normalization._BATCHES, "GPS_POSITION", real)
    assert normalize(tenant, "GPS_POSITION", now=_later()).status == "UP_TO_DATE"


def test_gps_etat_intermediaire_juste_quand_un_point_intermediaire_arrive_plus_tard(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    """P13 : lots dans l'ordre de réception ; un point déjà normalisé n'est jamais réécrit en sautant un
    point intermédiaire reçu mais pas encore traité (segment faux si l'exécution s'arrête entre deux lots)."""
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    arrival = {3: 0, 4: 0, 0: 60, 1: 60, 2: 120}  # 3 et 4 reçus d'abord, puis 0 et 1, enfin 2
    track = _track(base, base, 5)
    ids = _points(
        tenant,
        site,
        vehicle,
        [
            (rec, base + timedelta(minutes=1, seconds=arrival[i]), lat, acc)
            for i, (rec, _, lat, acc) in enumerate(track)
        ],
    )
    partial = normalize(tenant, "GPS_POSITION", batch_size=2, max_rows=4, now=_later())
    assert (partial.status, partial.rows_read) == ("PARTIAL", 4)
    rows = {row.gps_position_id: row for row in _gps(tenant)}
    assert set(rows) == {ids[0], ids[1], ids[3], ids[4]}
    # Le point 3 a pour précédent le point 2 (reçu, non encore traité), pas le point 1 : segment de 30 s.
    assert rows[ids[3]].prev_retained_position_id == ids[2]
    assert rows[ids[3]].segment_s == 30
    final = normalize(tenant, "GPS_POSITION", batch_size=2, now=_later())
    assert final.status == "UP_TO_DATE"
    chain = _gps(tenant)
    assert [r.gps_position_id for r in chain] == ids
    assert [r.prev_retained_position_id for r in chain] == [None, *ids[:4]]


def test_execution_a_blanc_et_bornes(client: TestClient, w: World) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    _points(tenant, site, vehicle, _track(base, base, 5))
    dry = normalize(tenant, "GPS_POSITION", dry_run=True, batch_size=2, now=_later())
    assert (dry.status, dry.dry_run, dry.rows_read, dry.batches) == ("UP_TO_DATE", True, 5, 3)
    assert dry.rows_written == 5
    assert _gps(tenant) == [] and _mark(tenant) is None
    # Plafond de lignes lues : travail restant signalé, reprise au passage suivant.
    capped = normalize(tenant, "GPS_POSITION", batch_size=2, max_rows=2, now=_later())
    assert (capped.status, capped.rows_read) == ("PARTIAL", 2)
    assert _mark(tenant).last_run_status == "PARTIAL"
    assert normalize(tenant, "GPS_POSITION", now=_later()).status == "UP_TO_DATE"
    assert len(_gps(tenant)) == 5
    # Point reçu après l'horizon (transaction peut-être encore ouverte) : laissé au passage suivant.
    (future,) = _points(tenant, site, vehicle, [(base + timedelta(minutes=5), datetime.now(UTC), LAT, 5.0)])
    normalize(tenant, "GPS_POSITION", now=datetime.now(UTC) - timedelta(minutes=5))
    assert future not in {r.gps_position_id for r in _gps(tenant)}
    with pytest.raises(ValueError, match="lot"):
        normalize(tenant, "GPS_POSITION", batch_size=0)
    with pytest.raises(ValueError, match="flux"):
        normalize(tenant, "FUEL", now=_later())  # type: ignore[arg-type]


# --- Pesées -------------------------------------------------------------------------------------------------


def test_pesees_statut_chaine_et_decision_tardive(client: TestClient, w: World) -> None:  # noqa: F811
    tenant = w.t.tenant_id
    _, mission = _loaded_mission(client, w, steps=("ARRIVED_UNLOADING", "UNLOADED"))
    rotation = mission["rotations"][0]["rotation_id"]
    bridge = _weighbridge(client, w)
    original = client.post(
        f"{API}/weighing-tickets", headers=w.dispatcher.headers, json=_ticket(rotation, bridge, "T-N1")
    ).json()
    body = {k: v for k, v in _ticket(rotation, bridge, "T-N1").items() if k != "rotation_id"}
    fixed = client.post(
        f"{API}/weighing-tickets/{original['weighing_ticket_id']}/correct",
        headers=w.ops.headers,
        json={**body, "tare_kg": 20_000, "reason_code": "ENTRY_ERROR"},
    ).json()
    run = normalize(tenant, "WEIGHING_TICKET", now=_later())
    assert run.status == "UP_TO_DATE" and run.rows_written == 2
    query = text(
        "SELECT weighing_ticket_id, status, counts_as_measured, root_ticket_id, correction_rank,"
        " replaced_by_ticket_id, net_kg, rule_version, normalized_at FROM weighing_ticket_normalized"
        " ORDER BY correction_rank"
    )

    def rows() -> list[Any]:
        with new_session() as db:
            set_tenant_context(db, tenant)
            return list(db.execute(query).all())

    first, second = rows()
    origin, fix = uuid.UUID(original["weighing_ticket_id"]), uuid.UUID(fixed["weighing_ticket_id"])
    assert (first.weighing_ticket_id, first.status, first.counts_as_measured) == (origin, "VOIDED", False)
    assert (first.root_ticket_id, first.correction_rank, first.replaced_by_ticket_id) == (origin, 0, fix)
    assert (second.weighing_ticket_id, second.status, second.counts_as_measured) == (fix, "VALID", True)
    assert (second.root_ticket_id, second.correction_rank, second.net_kg) == (origin, 1, 32_000)
    assert second.rule_version == RULE_VERSIONS["WEIGHING_TICKET"]
    snapshot = rows()
    again = normalize(tenant, "WEIGHING_TICKET", now=_later())
    assert (again.rows_written, rows()) == (0, snapshot)
    # Annulation décidée plus tard : écart visible à la réconciliation, résorbé au passage suivant.
    gone = client.post(
        f"{API}/weighing-tickets/{fixed['weighing_ticket_id']}/void",
        headers=w.ops.headers,
        json={"reason_code": "WRONG_VEHICLE"},
    )
    assert gone.status_code == 200, gone.text
    day = datetime.now(UTC).date()
    with new_session() as db:
        (line,) = reconcile_normalization_tenant(db, tenant, start=day, end=day)
    assert (line.flow, line.source_rows, line.normalized_rows, line.stale_rows, line.kept_rows) == (
        "WEIGHING_TICKET",
        2,
        2,
        1,
        1,
    )
    assert normalize(tenant, "WEIGHING_TICKET", now=_later()).rows_written == 1
    assert [r.status for r in rows()] == ["VOIDED", "VOIDED"]
    with new_session() as db:
        (line,) = reconcile_normalization_tenant(db, tenant, start=day, end=day)
    assert (line.stale_rows, line.kept_rows, line.pending_rows, line.missing_rows) == (0, 0, 0, 0)


# --- Isolation, réconciliation, CLI -------------------------------------------------------------------------


def test_isolation_inter_societes(client: TestClient, api: Api, w: World) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    (position,) = _points(tenant, site, vehicle, _track(base, base, 1))
    normalize(tenant, "GPS_POSITION", now=_later())
    other = api.tenant()
    # La société B ne traite que ses propres lignes et ne voit rien de A.
    assert normalize(other.tenant_id, "GPS_POSITION", now=_later()).rows_read == 0
    assert _gps(other.tenant_id) == [] and len(_gps(tenant)) == 1
    with new_session() as db:
        set_tenant_context(db, other.tenant_id)
        assert (
            db.execute(
                text("SELECT count(*) FROM normalization_watermark WHERE tenant_id = :t"), {"t": tenant}
            ).scalar()
            == 0
        )
        touched = db.execute(
            text("UPDATE gps_position_normalized SET quality = 'IMPRECISE' WHERE tenant_id = :t"),
            {"t": tenant},
        )
        assert getattr(touched, "rowcount", None) == 0
        with pytest.raises(DBAPIError):
            db.execute(
                text(
                    "INSERT INTO normalization_watermark (tenant_id, flow, rule_version) VALUES (:t,"
                    " 'WEIGHING_TICKET', 'x1')"
                ),
                {"t": tenant},
            )
        db.rollback()
    # Sans contexte société : aucune ligne ; le rôle applicatif ne supprime rien.
    with new_session() as db:
        assert db.execute(text("SELECT count(*) FROM gps_position_normalized")).scalar() == 0
        assert (
            db.execute(
                text("SELECT * FROM app.normalization_reconciliation(CURRENT_DATE, CURRENT_DATE)")
            ).all()
            == []
        )
    with new_session() as db:
        set_tenant_context(db, tenant)
        with pytest.raises(ProgrammingError):
            db.execute(
                text("DELETE FROM gps_position_normalized WHERE gps_position_id = :p"), {"p": position}
            )
        db.rollback()
    with new_session() as db:
        set_tenant_context(db, tenant)
        with pytest.raises(ProgrammingError):
            db.execute(text("DELETE FROM normalization_watermark"))
        db.rollback()


def test_reconciliation_ecarts_et_cli(
    client: TestClient,
    w: World,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    tenant, site, vehicle = _setup(client, w)
    now = datetime.now(UTC)
    base = now - timedelta(minutes=40)
    _points(tenant, site, vehicle, _track(base, now - timedelta(minutes=10), 3))
    day = base.date()
    with new_session() as db:
        (line,) = reconcile_normalization_tenant(db, tenant, start=day, end=day)
    assert (
        line.flow,
        line.site_id,
        line.source_rows,
        line.normalized_rows,
        line.pending_rows,
        line.missing_rows,
    ) == ("GPS_POSITION", site, 3, 0, 3, 0)
    from app.cli import main

    args = ["ingestion-normalize", "--tenant-id", str(tenant), "--flow", "gps"]
    capsys.readouterr()
    assert main([*args, "--dry-run"]) == 0
    (out,) = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out)["dry_run"] is True and json.loads(out)["rows_read"] == 3
    assert main(args) == 0
    (out,) = capsys.readouterr().out.strip().splitlines()
    result = json.loads(out)
    assert (result["status"], result["flow"], result["rows_written"]) == ("UP_TO_DATE", "GPS_POSITION", 3)
    assert main([*args, "--batch-size", "0"]) == 2
    # Ligne validée « dans le passé » (bien avant le curseur, au-delà de la fenêtre relue) : jamais traitée,
    # signalée comme manquante et non comme en attente.
    _points(tenant, site, vehicle, [(base + timedelta(minutes=5), now - timedelta(hours=3), LAT, 5.0)])
    with new_session() as db:
        set_tenant_context(db, tenant)
        db.execute(text("SET TRANSACTION READ ONLY"))
        (line,) = reconcile_normalization(db, start=day, end=day)
        assert db.execute(text("SELECT pg_current_xact_id_if_assigned()")).scalar() is None
        db.rollback()
    assert (line.source_rows, line.normalized_rows, line.pending_rows, line.missing_rows, line.kept_rows) == (
        4,
        3,
        0,
        1,
        3,
    )
    reconcile_args = [
        "ingestion-normalize-reconcile",
        "--tenant-id",
        str(tenant),
        "--from",
        str(day),
        "--to",
        str(day),
    ]
    capsys.readouterr()
    assert main(reconcile_args) == 0
    (out,) = capsys.readouterr().out.strip().splitlines()
    assert json.loads(out) == line.as_json()
    assert main([*reconcile_args[:-1], str(day - timedelta(days=1))]) == 2
    with new_session() as db:
        set_tenant_context(db, tenant)
        with pytest.raises(ValueError, match="31 jours"):
            reconcile_normalization(db, start=day - timedelta(days=31), end=day)
    # Verrou tenu : code 4.
    with get_engine().connect() as holder:
        assert try_lock(holder, tenant, "GPS_POSITION")
        holder.commit()
        capsys.readouterr()
        assert main(args) == 4
        unlock(holder, tenant, "GPS_POSITION")
        holder.commit()


def test_purge_de_la_position_emporte_la_ligne_normalisee(client: TestClient, w: World) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    first, second = _points(tenant, site, vehicle, _track(base, base, 2))
    normalize(tenant, "GPS_POSITION", now=_later())
    owner = _owner()
    try:
        with owner.begin() as conn:
            # Même mécanisme que `app.purge_gps_positions` (0056), limité à une ligne de cette société.
            conn.execute(text("ALTER TABLE fleet_gps_position NO FORCE ROW LEVEL SECURITY"))
            conn.execute(text("SELECT set_config('app.gps_retention_purge', 'on', true)"))
            conn.execute(text("DELETE FROM fleet_gps_position WHERE gps_position_id = :p"), {"p": first})
            conn.execute(text("ALTER TABLE fleet_gps_position FORCE ROW LEVEL SECURITY"))
    finally:
        owner.dispose()
    assert [r.gps_position_id for r in _gps(tenant)] == [second]


# --- Migration ----------------------------------------------------------------------------------------------


def test_migration_aller_retour(client: TestClient, w: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(minutes=30)
    _points(tenant, site, vehicle, _track(base, base, 2))
    normalize(tenant, "GPS_POSITION", now=_later())
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0114")
    assert len(_gps(tenant)) == 2
    command.downgrade(_alembic_config(), "0114")
    owner = _owner()
    try:
        with owner.connect() as conn:
            for table in ("normalization_watermark", "gps_position_normalized", "weighing_ticket_normalized"):
                assert conn.scalar(text("SELECT to_regclass(:t)"), {"t": f"public.{table}"}) is None
            assert conn.scalar(text("SELECT to_regclass('public.ix_fgp_received')")) is None
            assert (
                conn.scalar(text("SELECT to_regprocedure('app.normalization_reconciliation(date, date)')"))
                is None
            )
    finally:
        owner.dispose()
    command.upgrade(_alembic_config(), "head")
    # Les positions sources survivent ; les lignes dérivées se recalculent depuis le début.
    assert _gps(tenant) == [] and _mark(tenant) is None
    run = normalize(tenant, "GPS_POSITION", now=_later())
    assert (run.status, run.rows_written) == ("UP_TO_DATE", 2)


def test_gps_premier_point_aberrant_revise_par_les_suivants(client: TestClient, w: World) -> None:  # noqa: F811
    """Décision D1 (gps-norm-2) : un premier point faux, normalisé seul, est écarté quand deux points
    cohérents arrivent ensuite ; le premier point retenu devient le deuxième, le troisième s'y rattache."""
    tenant, site, vehicle = _setup(client, w)
    base = datetime.now(UTC) - timedelta(hours=1)
    (wrong,) = _points(tenant, site, vehicle, [(base, base + timedelta(minutes=1), LAT + 0.07, 5.0)])
    first = normalize(tenant, "GPS_POSITION", now=_later())
    assert first.status == "UP_TO_DATE"
    assert [(r.gps_position_id, r.quality, r.prev_retained_position_id) for r in _gps(tenant)] == [
        (wrong, "OK", None)
    ]
    later = base + timedelta(minutes=2)
    good, next_good = _points(
        tenant,
        site,
        vehicle,
        [
            (base + timedelta(seconds=30), later, LAT, 5.0),
            (base + timedelta(seconds=60), later, LAT + STEP, 5.0),
        ],
    )
    second = normalize(tenant, "GPS_POSITION", now=_later())
    assert second.status == "UP_TO_DATE"
    rows = _gps(tenant)
    assert [(r.gps_position_id, r.quality, r.prev_retained_position_id) for r in rows] == [
        (wrong, "IMPLAUSIBLE_JUMP", None),
        (good, "OK", None),
        (next_good, "OK", good),
    ]
    assert {r.rule_version for r in rows} == {"gps-norm-2"}
    # Une fois confirmé, le premier point retenu n'est plus remis en cause par un saut isolé.
    (jump,) = _points(tenant, site, vehicle, [(base + timedelta(seconds=90), later, LAT + 0.07, 5.0)])
    normalize(tenant, "GPS_POSITION", now=_later())
    assert [(r.gps_position_id, r.quality) for r in _gps(tenant)][1:] == [
        (good, "OK"),
        (next_good, "OK"),
        (jump, "IMPLAUSIBLE_JUMP"),
    ]
