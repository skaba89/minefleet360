"""FINAL99 P11-12 : purges de conservation GPS (migration 0117), approuvées, tracées, inactives par défaut.

Données FICTIVES. Les purges réelles sont exécutées dans une transaction du propriétaire **annulée** à la
fin du test (la purge parcourt toutes les sociétés de la base partagée) ; les vérifications se font dans
cette même transaction. Seule la commande `purge-gps --apply` est validée, avec une borne si ancienne
(100 ans) qu'elle ne supprime rien : elle prouve la trace d'audit sans toucher aux autres tests.
"""

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError

from alembic import command
from app.audit.partitions import check_partitions
from app.cli import main
from app.core.config import get_settings
from app.core.tenancy import PLATFORM_TENANT_ID
from tests.conftest import Api, TenantFixture
from tests.test_iot_review_decision_migration_0106 import _alembic_config
from tests.test_retention_simulation import _alert, _quarantine, _vehicle, _write

NOW = datetime.now(UTC).replace(microsecond=0)
OLD = NOW - timedelta(days=400)
CUTOFF = NOW - timedelta(days=300)
APPROVAL = "AVIS-JUR-TEST-0001"
REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def owner_engine() -> Iterator[Engine]:
    engine = create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def app_engine() -> Iterator[Engine]:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


def _positions(t: TenantFixture, vehicle: uuid.UUID, site: str, times: list[datetime]) -> None:
    """Un traceur fictif par engin (unicité appareil × instant)."""
    _write(
        t.tenant_id,
        "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, longitude, "
        "accuracy_m, recorded_at, received_at) VALUES (:tenant, :vehicle, :site, :device, 9.5, -13.7, 10, "
        ":at, :at)",
        [
            {
                "tenant": t.tenant_id,
                "vehicle": vehicle,
                "site": t.sites[site],
                "device": f"fictif-{vehicle}",
                "at": at,
            }
            for at in times
        ],
    )


def _incident(t: TenantFixture, vehicle: uuid.UUID, status: str) -> None:
    _write(
        t.tenant_id,
        "INSERT INTO hse_incident (tenant_id, site_id, number, category, severity, title, description, "
        "occurred_at, vehicle_id, status, reported_at, reported_by) VALUES (:tenant, :site, "
        "(SELECT COALESCE(max(number), 0) + 1 FROM hse_incident), 'NEAR_MISS', 'LOW', 'Incident fictif', "
        "'Description fictive de test', :at, :vehicle, :status, :at, :by)",
        [
            {
                "tenant": t.tenant_id,
                "site": t.sites["S1"],
                "vehicle": vehicle,
                "status": status,
                "at": OLD,
                "by": t.admin.user_id,
            }
        ],
    )


class World:
    def __init__(self, client: TestClient, api: Api) -> None:
        self.t, self.other = api.tenant(), api.tenant()
        self.free = _vehicle(client, self.t, "S1")  # aucune exception : positions anciennes purgeables
        self.alerted = _vehicle(client, self.t, "S1")  # alerte GPS ouverte
        self.incident = _vehicle(client, self.t, "S1")  # incident HSE en cours d'enquête
        self.closed = _vehicle(client, self.t, "S1")  # alerte close : ne protège plus
        for vehicle in (self.free, self.alerted, self.incident, self.closed):
            _positions(self.t, vehicle, "S1", [OLD + timedelta(minutes=i) for i in range(3)])
        _positions(self.t, self.free, "S1", [NOW - timedelta(days=10)])  # récente : conservée
        _alert(self.t, self.alerted, "S1", OLD, None)
        _alert(self.t, self.closed, "S1", OLD, OLD + timedelta(hours=1))
        _incident(self.t, self.incident, "INVESTIGATING")
        _quarantine(self.t, self.free, OLD, discarded=False)  # PENDING : jamais purgée
        _quarantine(self.t, self.free, OLD + timedelta(minutes=5), discarded=True)
        _quarantine(self.t, self.free, NOW - timedelta(days=10), discarded=True)  # récente
        self.other_vehicle = _vehicle(client, self.other, "S1")
        _positions(self.other, self.other_vehicle, "S1", [OLD + timedelta(minutes=i) for i in range(2)])


@pytest.fixture(scope="module")
def w(api: Api, client: TestClient) -> World:
    return World(client, api)


def _bypass(conn: Connection) -> None:
    """Lecture de contrôle par le propriétaire, dans la transaction annulée du test uniquement."""
    for table in ("fleet_gps_position", "fleet_gps_quarantined_position", "audit_event"):
        conn.execute(text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))


def _count(conn: Connection, table: str, vehicle: uuid.UUID, extra: str = "") -> int:
    return int(
        conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE vehicle_id = :v {extra}"),  # noqa: S608 — constantes
            {"v": vehicle},
        ).scalar_one()
    )


def _purge_events(conn: Connection, tenant_id: uuid.UUID, since: datetime) -> list[Any]:
    return list(
        conn.execute(
            text(
                "SELECT action, entity_type, actor_kind, actor_user_id, outcome, reason, after_data "
                "FROM audit_event WHERE tenant_id = :t AND occurred_at >= :since "
                "AND action IN ('gps.retention.purge', 'gps.quarantine.retention.purge') ORDER BY audit_seq"
            ),
            {"t": tenant_id, "since": since},
        ).all()
    )


def _forced(conn: Connection, table: str) -> bool:
    return bool(
        conn.execute(
            text("SELECT relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"), {"t": table}
        ).scalar_one()
    )


def test_real_purge_is_refused_without_approval_reference(w: World, owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        for function in ("app.purge_gps_positions", "app.purge_gps_quarantined_positions"):
            for ref in (None, "", "x", "avis juridique ; DROP", "a" * 81):
                with conn.begin():
                    if ref is not None:
                        conn.execute(
                            text("SELECT set_config('app.retention_approval_ref', :r, true)"), {"r": ref}
                        )
                    with pytest.raises(DBAPIError) as refused:
                        conn.execute(text(f"SELECT {function}(:c, false)"), {"c": CUTOFF})
                    assert getattr(refused.value.orig, "sqlstate", None) == "MF003", (function, ref)
        # La simulation, elle, n'exige rien et ne supprime rien.
        with conn.begin():
            assert (
                conn.execute(text("SELECT app.purge_gps_positions(:c, true)"), {"c": CUTOFF}).scalar_one()
                >= 6
            )
            _bypass(conn)
            assert _count(conn, "fleet_gps_position", w.free) == 4
            conn.rollback()


def test_gps_purge_preserves_exceptions_audits_each_tenant_and_restores_rls(
    w: World, owner_engine: Engine
) -> None:
    with owner_engine.connect() as conn, conn.begin():
        started = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
        conn.execute(text("SELECT set_config('app.tenant_id', 'contexte-appelant', true)"))
        conn.execute(text("SELECT set_config('app.retention_approval_ref', :r, true)"), {"r": APPROVAL})
        dry = conn.execute(text("SELECT app.purge_gps_positions(:c, true)"), {"c": CUTOFF}).scalar_one()
        deleted = conn.execute(text("SELECT app.purge_gps_positions(:c, false)"), {"c": CUTOFF}).scalar_one()
        assert deleted == dry  # la simulation annonce exactement ce que la purge supprime
        # Contexte de l'appelant restauré, RLS forcée rétablie.
        assert conn.execute(text("SELECT current_setting('app.tenant_id', true)")).scalar_one() == (
            "contexte-appelant"
        )
        assert _forced(conn, "fleet_gps_position") and _forced(conn, "audit_event")
        _bypass(conn)
        assert _count(conn, "fleet_gps_position", w.free) == 1  # seule la position récente reste
        assert _count(conn, "fleet_gps_position", w.closed) == 0  # alerte close : aucune protection
        assert _count(conn, "fleet_gps_position", w.alerted) == 3  # alerte GPS ouverte
        assert _count(conn, "fleet_gps_position", w.incident) == 3  # incident HSE ouvert
        assert _count(conn, "fleet_gps_position", w.other_vehicle) == 0
        # Aucun orphelin dérivé : la normalisation suit la position (ON DELETE CASCADE, 0115).
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM gps_position_normalized n WHERE NOT EXISTS (SELECT 1 FROM "
                    "fleet_gps_position p WHERE p.tenant_id = n.tenant_id "
                    "AND p.gps_position_id = n.gps_position_id)"
                )
            ).scalar_one()
            == 0
        )
        mine = _purge_events(conn, w.t.tenant_id, started)
        assert len(mine) == 1
        event = mine[0]
        assert (event.action, event.entity_type, event.actor_kind, event.actor_user_id, event.outcome) == (
            "gps.retention.purge",
            "fleet_gps_position",
            "SYSTEM",
            None,
            "SUCCESS",
        )
        assert APPROVAL in event.reason
        assert event.after_data["deleted_rows"] == 6 and event.after_data["preserved_rows"] == 6
        assert event.after_data["approval_ref"] == APPROVAL and event.after_data["scope"] == "tenant"
        others = _purge_events(conn, w.other.tenant_id, started)
        assert [e.after_data["deleted_rows"] for e in others] == [2]  # trace propre à chaque société
        platform = _purge_events(conn, PLATFORM_TENANT_ID, started)
        assert len(platform) == 1 and platform[0].after_data["deleted_rows"] == deleted
        assert platform[0].after_data["scope"] == "platform"
        # Traces écrites dans la partition du mois : la partition par défaut reste vide (P8-04).
        assert check_partitions(conn, 3).default_empty
        conn.rollback()


def test_quarantine_purge_only_removes_old_discarded_rows_and_is_audited(
    w: World, owner_engine: Engine
) -> None:
    with owner_engine.connect() as conn, conn.begin():
        started = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
        conn.execute(text("SELECT set_config('app.retention_approval_ref', :r, true)"), {"r": APPROVAL})
        dry = conn.execute(
            text("SELECT app.purge_gps_quarantined_positions(:c, true)"), {"c": CUTOFF}
        ).scalar_one()
        deleted = conn.execute(
            text("SELECT app.purge_gps_quarantined_positions(:c, false)"), {"c": CUTOFF}
        ).scalar_one()
        assert deleted == dry >= 1
        assert _forced(conn, "fleet_gps_quarantined_position")
        _bypass(conn)
        q = "fleet_gps_quarantined_position"
        assert _count(conn, q, w.free, "AND status = 'PENDING'") == 1  # jamais revue : conservée
        assert _count(conn, q, w.free, "AND status = 'DISCARDED'") == 1  # la récente seulement
        mine = _purge_events(conn, w.t.tenant_id, started)
        assert [(e.action, e.after_data["deleted_rows"], e.after_data["preserved_rows"]) for e in mine] == [
            ("gps.quarantine.retention.purge", 1, 1)
        ]
        assert _purge_events(conn, w.other.tenant_id, started) == []  # rien chez l'autre société
        assert len(_purge_events(conn, PLATFORM_TENANT_ID, started)) == 1
        conn.rollback()


def test_application_role_can_neither_purge_nor_delete(w: World, app_engine: Engine) -> None:
    with app_engine.connect() as conn:
        for sql in (
            "SELECT app.purge_gps_quarantined_positions(:c, true)",
            "SELECT app.purge_gps_positions(:c, true)",
            "SELECT app.retention_approval_ref()",
        ):
            with pytest.raises(DBAPIError):
                conn.execute(text(sql), {"c": CUTOFF})
            conn.rollback()
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
        with pytest.raises(DBAPIError):
            conn.execute(
                text("DELETE FROM fleet_gps_quarantined_position WHERE vehicle_id = :v"), {"v": w.free}
            )
        conn.rollback()
        # Une société ne peut pas fabriquer une trace de purge pour une autre.
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
        with pytest.raises(DBAPIError):
            conn.execute(
                text(
                    "INSERT INTO audit_event (tenant_id, actor_kind, action, entity_type, outcome) "
                    "VALUES (:o, 'SYSTEM', 'gps.retention.purge', 'fleet_gps_position', 'SUCCESS')"
                ),
                {"o": w.other.tenant_id},
            )
        conn.rollback()


def test_owner_retention_policies_are_tenant_bound(owner_engine: Engine, w: World) -> None:
    """Sans contexte société, le propriétaire ne lit aucune alerte ni incident (politiques 0117 bornées)."""
    with owner_engine.connect() as conn, conn.begin():
        assert conn.execute(text("SELECT count(*) FROM gps_alert")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM hse_incident")).scalar_one() == 0
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
        assert conn.execute(text("SELECT count(DISTINCT tenant_id) FROM gps_alert")).scalar_one() == 1
        with pytest.raises(DBAPIError):  # politique d'audit limitée aux deux actions de purge
            with conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO audit_event (tenant_id, actor_kind, action, entity_type, outcome) "
                        "VALUES (:t, 'SYSTEM', 'user.login', 'user_account', 'SUCCESS')"
                    ),
                    {"t": w.t.tenant_id},
                )
        conn.rollback()


def test_cli_simulates_by_default_and_refuses_real_purge_without_approved_duration(
    w: World, owner_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    def positions() -> int:
        with owner_engine.connect() as conn, conn.begin():
            _bypass(conn)
            total = _count(conn, "fleet_gps_position", w.free)
            conn.rollback()
            return total

    before = positions()
    assert main(["purge-gps", "--days", "300"]) == 0
    assert "SIMULATION" in capsys.readouterr().out
    assert main(["purge-gps", "--target", "quarantine", "--days", "300"]) == 0
    assert "SIMULATION" in capsys.readouterr().out
    # Aucune durée approuvée par défaut : MF_GPS_RETENTION_DAYS ne suffit jamais à supprimer.
    assert main(["purge-gps", "--apply"]) == 2
    assert "durée approuvée" in capsys.readouterr().err
    assert main(["purge-gps", "--apply", "--days", "300"]) == 2
    assert "approuve" in capsys.readouterr().err
    assert main(["purge-gps", "--apply", "--days", "300", "--approval", "texte libre"]) == 2
    assert main(["purge-gps", "--apply", "--days", "3", "--approval", APPROVAL]) == 2
    assert positions() == before  # rien supprimé par les simulations ni les refus


def test_cli_real_purge_writes_platform_audit_trace(owner_engine: Engine, app_engine: Engine) -> None:
    """Borne à 100 ans : aucune ligne supprimée, mais l'exécution réelle est tracée."""
    with app_engine.connect() as conn:
        started = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
        conn.rollback()
    assert main(["purge-gps", "--apply", "--days", "36500", "--approval", APPROVAL]) == 0
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(PLATFORM_TENANT_ID)})
        events = _purge_events(conn, PLATFORM_TENANT_ID, started)
    assert [(e.after_data["deleted_rows"], e.after_data["approval_ref"]) for e in events] == [(0, APPROVAL)]


def test_no_purge_is_scheduled_or_automated() -> None:
    """Aucune minuterie, tâche planifiée, script ni workflow n'exécute une purge de conservation."""
    needles = ("purge-gps", "purge_gps_positions", "purge_gps_quarantined_positions")
    roots = [REPO / "infra", REPO / "scripts", REPO / ".github"]
    files = [path for root in roots for path in root.rglob("*") if path.is_file()]
    assert len(files) > 20  # garde-fou : les dossiers d'exploitation sont bien parcourus
    offenders = [
        str(path.relative_to(REPO))
        for path in files
        if any(n in path.read_text(encoding="utf-8", errors="ignore") for n in needles)
    ]
    assert offenders == []


def test_migration_0117_round_trip(owner_engine: Engine) -> None:
    def state() -> tuple[Any, ...]:
        with owner_engine.connect() as conn:
            return (
                conn.scalar(
                    text(
                        "SELECT to_regprocedure('app.purge_gps_quarantined_positions(timestamptz, boolean)')"
                    )
                ),
                conn.scalar(
                    text("SELECT count(*) FROM pg_policies WHERE policyname LIKE 'retention_owner_%'")
                ),
                "audit_event"
                in conn.scalar(
                    text(
                        "SELECT pg_get_functiondef("
                        "'app.purge_gps_positions(timestamptz, boolean)'::regprocedure)"
                    )
                ),
            )

    command.downgrade(_alembic_config(), "0116")
    try:
        assert state() == (None, 0, False)  # fonction de 0056 rétablie à l'identique
    finally:
        command.upgrade(_alembic_config(), "head")
    restored = state()
    assert restored[0] is not None and restored[1:] == (3, True)
