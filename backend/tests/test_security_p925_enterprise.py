"""P9-25 : tests d'attaque transverses sur les ajouts de la phase 9 (#1045 à #1053).

Complètent les tests propres à chaque lot (qui couvrent déjà l'essentiel de l'isolation) sur quatre points :

1. Catalogue : les tables ajoutées par 0113 et 0114 sont sous RLS forcée, sans UPDATE, DELETE ni
   TRUNCATE pour le rôle applicatif, avec un trigger d'ajout seul ; la réconciliation d'ingestion
   s'exécute avec les droits de l'appelant et un `search_path` figé.
2. Oracle d'existence : pour le trajet GPS, les suggestions de dispatching et l'analyse carburant, une
   ressource d'une autre société, d'un autre site ou inexistante donne exactement la même réponse 404
   (au `request_id` près) ; un rôle sans la permission reçoit le même 403 que la ressource existe ou
   non. Une lecture refusée ne laisse aucune trace d'audit « lecture » (rien n'a été lu).
3. Ingestion machine : le secret du jeton d'un traceur n'apparaît ni dans les journaux applicatifs ni dans le
   journal d'ingestion, que le message soit accepté ou refusé.
4. Passerelle IA : la clé ne sort jamais d'une représentation des réglages.

Données entièrement fictives ; aucun appel réseau sortant.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Api
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_assignment import _vehicle as _assigned_vehicle
from tests.test_gps_simulateur_degrades import _envoi, _tracker
from tests.test_gps_track_intelligence import _vehicle

# Tables créées par les migrations 0113 (journal d'ingestion) et 0114 (seuils et anomalies de qualité).
APPEND_ONLY_TABLES = (
    "ingestion_journal",
    "data_quality_threshold",
    "data_quality_anomaly",
    "data_quality_anomaly_event",
)
TRACK_PARAMS = {"purpose": "OPERATIONS_REVIEW"}


def _strip(resp: Any) -> dict[str, Any]:
    body = resp.json()
    assert isinstance(body, dict), resp.text
    return {k: v for k, v in body.items() if k != "request_id"}


def _owner() -> Any:
    return create_engine(get_settings().database_url(owner=True), pool_size=1, max_overflow=0)


# --- 1. Catalogue -------------------------------------------------------------------------------------------


def test_new_phase9_tables_are_forced_rls_append_only_without_update_delete_grants() -> None:
    engine = _owner()
    try:
        with engine.connect() as conn:
            for table in APPEND_ONLY_TABLES:
                row = conn.execute(
                    text(
                        "SELECT c.relrowsecurity, c.relforcerowsecurity,"
                        " (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname) AS policies,"
                        " (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid = c.oid AND NOT t.tgisinternal"
                        "   AND t.tgfoid = 'app.tg_append_only'::regproc) AS append_only"
                        " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
                        " WHERE n.nspname = 'public' AND c.relname = :t"
                    ),
                    {"t": table},
                ).one()
                assert row.relrowsecurity and row.relforcerowsecurity, table
                assert row.policies >= 1, table
                assert row.append_only == 1, table
                privileges = {
                    p: conn.scalar(
                        text("SELECT has_table_privilege('mf_app', :t, :p)"), {"t": f"public.{table}", "p": p}
                    )
                    for p in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
                }
                assert privileges == {
                    "SELECT": True,
                    "INSERT": True,
                    "UPDATE": False,
                    "DELETE": False,
                    "TRUNCATE": False,
                    "REFERENCES": False,
                    "TRIGGER": False,
                }, table
            # Réconciliation : droits de l'appelant (jamais SECURITY DEFINER) et chemin de recherche figé.
            fn = conn.execute(
                text(
                    "SELECT p.prosecdef, p.proconfig FROM pg_proc p"
                    " WHERE p.oid = to_regprocedure('app.ingestion_reconciliation(date, date)')"
                )
            ).one()
            assert fn.prosecdef is False
            assert any(c.startswith("search_path=") for c in fn.proconfig or [])
    finally:
        engine.dispose()


def test_reconciliation_without_tenant_context_reads_nothing(client: TestClient, w: World) -> None:  # noqa: F811
    """Un appel sans contexte de société (tâche mal configurée) ne voit aucune ligne, même s'il en existe."""
    vehicle = _assigned_vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    assert _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(seconds=1)) == 204
    today = datetime.now(UTC).date()
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        mine = db.execute(
            text("SELECT * FROM app.ingestion_reconciliation(:a, :b)"), {"a": today, "b": today}
        ).all()
        assert sum(r.accepted for r in mine) >= 1
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.connect() as conn:
            assert conn.scalar(text("SELECT current_setting('app.tenant_id', true)")) in (None, "")
            rows = conn.execute(
                text("SELECT * FROM app.ingestion_reconciliation(:a, :b)"), {"a": today, "b": today}
            ).all()
            assert rows == []
            assert conn.scalar(text("SELECT count(*) FROM ingestion_journal")) == 0
            conn.rollback()
    finally:
        engine.dispose()


# --- 2. Oracle d'existence : 404 indiscernable, 403 indépendant de l'existence ------------------------------


def _track_reads(tenant_id: uuid.UUID, vehicle: str) -> int:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return int(
            db.scalar(
                text(
                    "SELECT count(*) FROM audit_event WHERE action = 'fleet.gps.track.read'"
                    " AND entity_id = CAST(:v AS uuid)"
                ),
                {"v": vehicle},
            )
        )


def test_gps_track_gives_the_same_404_for_foreign_other_site_and_missing_vehicles(
    client: TestClient, api: Api
) -> None:
    a, b = api.tenant(), api.tenant()
    vehicle = _vehicle(client, a)  # site S1 de A
    ops_s2 = api.user(a, "OPS_MANAGER", "SITE", "S2")
    foreign_ops = api.user(b, "OPS_MANAGER")
    url = f"{API}/vehicles/{{}}/gps/track"

    missing = client.get(url.format(uuid.uuid4()), headers=foreign_ops.headers, params=TRACK_PARAMS)
    assert missing.status_code == 404, missing.text
    for headers in (foreign_ops.headers, ops_s2.headers):
        denied = client.get(url.format(vehicle), headers=headers, params=TRACK_PARAMS)
        assert denied.status_code == 404, denied.text
        assert _strip(denied) == _strip(missing)
    # Rien n'a été lu : aucune trace « lecture de trajet » chez A ni chez B.
    assert _track_reads(a.tenant_id, vehicle) == 0
    assert _track_reads(b.tenant_id, vehicle) == 0

    # Sans la permission : le même 403, que l'engin existe, soit d'une autre société ou n'existe pas.
    dispatcher = api.user(a, "DISPATCHER", "SITE", "S1")
    foreign_dispatcher = api.user(b, "DISPATCHER", "SITE", "S1")
    refusals = [
        client.get(url.format(target), headers=who.headers, params=TRACK_PARAMS)
        for who, target in (
            (dispatcher, vehicle),
            (dispatcher, uuid.uuid4()),
            (foreign_dispatcher, vehicle),
        )
    ]
    assert {r.status_code for r in refusals} == {403}, [r.text for r in refusals]
    assert len({str(sorted(_strip(r).items())) for r in refusals}) == 1

    # Témoin : le propriétaire légitime lit, et sa lecture est journalisée.
    ops = api.user(a, "OPS_MANAGER")
    allowed = client.get(url.format(vehicle), headers=ops.headers, params=TRACK_PARAMS)
    assert allowed.status_code == 200, allowed.text
    assert _track_reads(a.tenant_id, vehicle) == 1


def test_dispatch_suggestions_same_404_for_foreign_out_of_scope_and_missing_site(
    client: TestClient, api: Api
) -> None:
    a, b = api.tenant(), api.tenant()
    url = f"{API}/sites/{{}}/dispatch/suggestions"
    foreign = api.user(b, "OPS_MANAGER")
    dispatcher_s2 = api.user(a, "DISPATCHER", "SITE", "S2")
    missing = client.get(url.format(uuid.uuid4()), headers=foreign.headers)
    assert missing.status_code == 404, missing.text
    for headers in (foreign.headers, dispatcher_s2.headers):
        denied = client.get(url.format(a.sites["S1"]), headers=headers)
        assert denied.status_code == 404, denied.text
        assert _strip(denied) == _strip(missing)
    mechanic = api.user(a, "MECHANIC", "SITE", "S1")
    refusals = [
        client.get(url.format(site), headers=mechanic.headers)
        for site in (a.sites["S1"], b.sites["S1"], uuid.uuid4())
    ]
    assert {r.status_code for r in refusals} == {403}
    assert len({str(sorted(_strip(r).items())) for r in refusals}) == 1


def test_fuel_analysis_same_404_for_foreign_out_of_scope_and_missing_site(
    client: TestClient, api: Api
) -> None:
    a, b = api.tenant(), api.tenant()
    url = f"{API}/fuel/dashboard"
    foreign = api.user(b, "OPS_MANAGER")
    s1_only = api.user(a, "FUEL_MANAGER", "SITE", "S1")
    params = {"analysis": "true"}
    missing = client.get(url, headers=foreign.headers, params={**params, "site_id": str(uuid.uuid4())})
    assert missing.status_code == 404, missing.text
    for who, site in ((foreign, a.sites["S1"]), (s1_only, a.sites["S2"])):
        denied = client.get(url, headers=who.headers, params={**params, "site_id": str(site)})
        assert denied.status_code == 404, denied.text
        assert _strip(denied) == _strip(missing)
    mechanic = api.user(a, "MECHANIC", "SITE", "S1")
    refusals = [
        client.get(url, headers=mechanic.headers, params={**params, "site_id": str(site)})
        for site in (a.sites["S1"], b.sites["S1"], uuid.uuid4())
    ]
    assert {r.status_code for r in refusals} == {403}
    assert len({str(sorted(_strip(r).items())) for r in refusals}) == 1


# --- 3. Ingestion machine : aucun secret de jeton dans les journaux -----------------------------------------


def test_tracker_token_secret_never_reaches_logs_or_ingestion_journal(
    client: TestClient,
    w: World,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    vehicle = _assigned_vehicle(client, w)
    device, token = _tracker(client, w, vehicle)
    secret = token.rpartition(".")[2]
    assert len(secret) >= 16
    prefix = token.rpartition(".")[0]
    forged = f"{prefix}.{secret[1:]}{'A' if secret[0] != 'A' else 'B'}"
    with caplog.at_level(logging.DEBUG):
        assert _envoi(client, token, device, 1, datetime.now(UTC) + timedelta(seconds=1)) == 204
        # Refus métier journalisé (trop ancien) puis refus d'authentification (jamais journalisé).
        assert _envoi(client, token, device, 2, datetime.now(UTC) - timedelta(days=3)) in (409, 422)
        assert _envoi(client, forged, device, 3, datetime.now(UTC) + timedelta(seconds=1)) == 401
    assert secret not in caplog.text
    assert forged.rpartition(".")[2] not in caplog.text
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        rows = db.execute(text("SELECT to_jsonb(j)::text AS doc FROM ingestion_journal j")).scalars().all()
    assert len(rows) >= 2
    for doc in rows:
        assert secret not in doc and "Bearer" not in doc
    # Le journal ne garde qu'une empreinte du message, jamais ses coordonnées brutes.
    engine = _owner()
    try:
        with engine.connect() as conn:
            columns = set(
                conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns"
                        " WHERE table_schema = 'public' AND table_name = 'ingestion_journal'"
                    )
                ).scalars()
            )
    finally:
        engine.dispose()
    assert not columns & {"payload", "body", "raw", "token", "latitude", "longitude", "authorization"}
    assert "payload_digest" in columns


# --- 4. Passerelle IA : la clé ne sort pas des réglages -----------------------------------------------------


def test_ai_gateway_key_is_never_rendered_by_settings() -> None:
    key = "cle-fictive-" + uuid.uuid4().hex + uuid.uuid4().hex
    settings = Settings(  # type: ignore[call-arg]
        ai_gateway_enabled=True, ai_gateway_url="https://passerelle.invalid", ai_gateway_api_key=key
    )
    assert key not in repr(settings)
    assert key not in str(settings)
    assert key not in settings.model_dump_json()
    assert key not in str(settings.model_dump())
    assert settings.ai_gateway_api_key is not None
    assert settings.ai_gateway_api_key.get_secret_value() == key
    # Coupée par défaut, quelle que soit la présence d'une adresse ou d'une clé ailleurs.
    assert Settings().ai_gateway_enabled is False  # type: ignore[call-arg]
