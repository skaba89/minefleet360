"""Relevé d'observabilité P9-28 (infra/deploy/observability_sql.py) exécuté sur le schéma réel (head).

Vérifie que les requêtes du collecteur sont valides, en lecture seule, qu'elles ne renvoient que des agrégats
et que, sous la RLS forcée, le rôle applicatif ne voit que la société de son contexte (aucune fuite).
"""

import importlib.util
import json
import sys
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from tests.conftest import API, Api, TenantFixture

_PATH = Path(__file__).resolve().parents[2] / "infra" / "deploy" / "observability_sql.py"
_spec = importlib.util.spec_from_file_location("observability_sql", _PATH)
assert _spec and _spec.loader
obs = importlib.util.module_from_spec(_spec)
sys.modules["observability_sql"] = obs
_spec.loader.exec_module(obs)

ALL = dict.fromkeys(obs.FEATURE_KEYS, True)


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    created = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    yield created
    created.dispose()


def _vehicle(client: TestClient, t: TenantFixture) -> str:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites["S1"]),
            "vehicle_category_id": category,
            "fleet_number": f"O-{uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["vehicle_id"])


def _read(engine: Engine, query: str, tenant: TenantFixture | None) -> dict[str, Any]:
    """Même enveloppe que le collecteur : transaction READ ONLY, UTC, annulée en fin de lecture."""
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        conn.execute(text("SET LOCAL TimeZone = 'UTC'"))
        if tenant is not None:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.tenant_id)})
        value = conn.execute(text(query)).scalar_one()
        conn.rollback()
    result: dict[str, Any] = json.loads(value)
    return result


def test_detection_des_objets_au_schema_courant(engine: Engine) -> None:
    assert obs.parse_features(_read(engine, obs.FEATURES_QUERY, None)) == ALL


def test_releve_limite_a_la_societe_du_contexte_et_age_gps(
    engine: Engine, api: Api, client: TestClient
) -> None:
    mine, other = api.tenant(), api.tenant()
    received = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=7)
    vehicle = _vehicle(client, mine)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(mine.tenant_id)})
        conn.execute(
            text(
                "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude,"
                " longitude, accuracy_m, recorded_at, received_at)"
                " VALUES (:t, :v, :s, 'traceur-fictif', 9.5, -13.7, 10, :at, :at)"
            ),
            {"t": str(mine.tenant_id), "v": vehicle, "s": str(mine.sites["S1"]), "at": received},
        )

    snapshot = _read(engine, obs.snapshot_query(ALL), mine)

    assert snapshot["schema"] == obs.SCHEMA_VERSION
    assert snapshot["features"] == ALL
    assert snapshot["database"]["in_recovery"] is False
    codes = [t["code"] for t in snapshot["tenants"]]
    assert codes == [mine.code], "la RLS doit masquer toute autre société"
    assert other.code not in json.dumps(snapshot)
    tenant = snapshot["tenants"][0]
    assert tenant["gps_last_received_at"] == received.strftime("%Y-%m-%dT%H:%M:%SZ")
    assert tenant["journal_last_received_at"] is None
    assert tenant["normalization"] == []
    assert set(tenant) == {
        "code",
        "demo",
        "status",
        "gps_last_received_at",
        "journal_last_received_at",
        "normalization",
    }
    audit = snapshot["audit_partitions"]
    assert isinstance(audit["covered_months"], int) and audit["covered_months"] >= -1
    assert audit["scan_months"] == obs.AUDIT_SCAN_MONTHS
    assert audit["default_bytes"] == 0
    # Aucune coordonnée ni identifiant d'engin dans le relevé.
    assert "-13.7" not in json.dumps(snapshot) and "traceur-fictif" not in json.dumps(snapshot)


def test_sans_contexte_aucune_societe(engine: Engine, api: Api) -> None:
    api.tenant()
    assert _read(engine, obs.snapshot_query(ALL), None)["tenants"] == []


def test_objets_absents_jamais_nommes(engine: Engine) -> None:
    none = dict.fromkeys(obs.FEATURE_KEYS, False)
    query = obs.snapshot_query(none)
    for absent in ("ingestion_journal", "normalization_watermark", "audit_event"):
        assert f"FROM {absent}" not in query and f"public.{absent}" not in query
    snapshot = _read(engine, query, None)
    assert snapshot["audit_partitions"] is None


def test_couverture_identique_a_check_partitions(engine: Engine) -> None:
    from app.audit.partitions import check_partitions

    with engine.connect() as conn:
        report = check_partitions(conn, 1)
        conn.rollback()
    snapshot = _read(engine, obs.snapshot_query(ALL), None)
    assert snapshot["audit_partitions"]["covered_months"] == min(report.covered_months, obs.AUDIT_SCAN_MONTHS)


def test_lecture_seule_refuse_toute_ecriture(engine: Engine) -> None:
    script = obs.read_only_script(obs.FEATURES_QUERY)
    assert "READ ONLY" in script and script.rstrip().endswith("ROLLBACK;")
    with engine.connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        with pytest.raises(DBAPIError):
            conn.execute(text("CREATE TEMP TABLE obs_probe (x int)"))
        conn.rollback()


def test_detection_rejette_une_reponse_inattendue() -> None:
    with pytest.raises(ValueError):
        obs.parse_features({"ingestion_journal": True})
    with pytest.raises(ValueError):
        obs.parse_features({**ALL, "ingestion_journal": "yes"})
