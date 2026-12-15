"""Lot 20 (P7) — supervision et résilience : sondes, dépendance PostgreSQL dégradée, fuites.

Scénarios reproductibles sur la base *_test de l'exécution, jamais sur le service PostgreSQL partagé :
- indisponibilité : droit CONNECT du rôle applicatif retiré sur la seule base courante (propriétaire
  mf_owner), puis fermeture de ses connexions sur cette base (filtre ``datname``) ;
- serveur muet : socket local qui accepte la connexion TCP sans jamais répondre (PostgreSQL bloqué) ;
- redémarrage : ``pg_terminate_backend`` filtré sur la base courante et le rôle applicatif.

Aucun secret n'est affiché : les assertions vérifient leur absence, sans les imprimer.
"""

import asyncio
import io
import json
import logging
import os
import re
import socket
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.db import dispose_engine, get_engine, new_session
from app.core.logging import JsonFormatter
from app.fleet.gps_notification_listener import GpsNotificationHub
from app.fleet.gps_notifications import notify_gps_position
from tests.conftest import API, PASSWORD, Api

# Budget de la sonde externe (infra/deploy/probe-database.sh : --max-time 12) : la préparation doit
# répondre avant, sinon la sonde conclut à une panne réseau et chaque appel immobilise un thread.
PROBE_BUDGET_SECONDS = 12
ERROR_KEYS = {"code", "message_fr", "details", "request_id"}


def _app_dsn() -> str:
    settings = get_settings()
    assert settings.env == "test" and settings.db_name.endswith("_test")
    return settings.database_url().set(drivername="postgresql").render_as_string(hide_password=False)


def _owner_engine() -> Engine:
    settings = get_settings()
    assert settings.env == "test" and settings.db_name.endswith("_test")
    return create_engine(settings.database_url(owner=True), poolclass=NullPool)


def _terminate_app_backends(pids: list[int] | None = None) -> int:
    """Ferme les connexions du rôle applicatif sur CETTE base seulement (jamais d'autre base)."""
    with psycopg.connect(_app_dsn(), autocommit=True) as conn:
        row = conn.execute(
            "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity"
            " WHERE datname = current_database() AND usename = current_user"
            " AND pid <> pg_backend_pid() AND (%(pids)s::int[] IS NULL OR pid = ANY(%(pids)s::int[]))",
            {"pids": pids},
        ).fetchone()
    assert row is not None
    return int(row[0])


@contextmanager
def _database_refusing_connections() -> Iterator[None]:
    """Base courante fermée au rôle applicatif, ses connexions existantes coupées, puis rétablie.

    Amorçage (infra/db/init/00_bootstrap.sh) : PUBLIC n'a pas CONNECT, seul mf_app l'a reçu. Le
    propriétaire retire puis rend ce droit sur la base courante uniquement.
    """
    engine = _owner_engine()
    name = get_settings().db_name
    assert name.endswith("_test")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as owner:
        public_connect = owner.execute(
            text(
                "SELECT count(*) FROM pg_database d,"
                " aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a"
                " WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'CONNECT'"
            )
        ).scalar_one()
        if public_connect:
            pytest.skip("CONNECT accordé à PUBLIC : base non amorcée par 00_bootstrap.sh")
        quoted = owner.dialect.identifier_preparer.quote(name)
        # La connexion de terminaison est ouverte AVANT le retrait du droit de connexion.
        with psycopg.connect(_app_dsn(), autocommit=True) as killer:
            owner.execute(text(f"REVOKE CONNECT ON DATABASE {quoted} FROM mf_app"))
            try:
                killer.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND usename = current_user"
                    " AND pid <> pg_backend_pid()"
                )
                yield
            finally:
                owner.execute(text(f"GRANT CONNECT ON DATABASE {quoted} TO mf_app"))
    engine.dispose()


@contextmanager
def _database_settings(**env: str) -> Iterator[None]:
    """Remplace temporairement la cible de connexion du moteur applicatif, puis la rétablit."""
    previous = {key: os.environ.get(key) for key in env}
    os.environ.update(env)
    get_settings.cache_clear()
    dispose_engine()
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        get_settings.cache_clear()
        dispose_engine()


@contextmanager
def _captured_logs() -> Iterator[io.StringIO]:
    """Journaux JSON de production (JsonFormatter), niveau DEBUG, tous loggers confondus."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.setLevel(logging.DEBUG)
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield stream
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)


def _secrets() -> list[str]:
    settings = get_settings()
    values = [PASSWORD, settings.app_password.get_secret_value()]
    for optional in (settings.owner_password, settings.jwt_secret):
        if optional is not None:
            values.append(optional.get_secret_value())
    return [v for v in values if v]


def _assert_no_internal_details(body: str) -> None:
    settings = get_settings()
    lowered = body.lower()
    for marker in (
        "traceback",
        'file "',
        "psycopg",
        "sqlalchemy",
        "operationalerror",
        "postgresql://",
        "mf_app",
        "mf_owner",
        settings.db_name.lower(),
        "select ",
    ):
        assert marker not in lowered, marker
    for secret in _secrets():
        assert secret not in body


def _duration_ms(value: str) -> int:
    match = re.fullmatch(r"(\d+)(ms|s|min)?", value)
    assert match is not None, value
    factor = {"ms": 1, "s": 1000, "min": 60_000, None: 1}[match.group(2)]
    return int(match.group(1)) * factor


# ---------------------------------------------------------------------------------------------
# Liveness / readiness
# ---------------------------------------------------------------------------------------------


def test_sondes_publiques_ne_revelent_que_le_statut(client: TestClient) -> None:
    for path in ("/health", "/ready"):
        resp = client.get(f"{API}{path}")
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
        assert resp.headers["cache-control"] == "no-store"
        _assert_no_internal_details(resp.text)
        # Ni version applicative, ni identification du serveur ou de la base dans les en-têtes.
        assert "x-powered-by" not in resp.headers
        assert "0.1.0" not in json.dumps(dict(resp.headers))


def test_liveness_ne_depend_pas_de_la_base(client: TestClient) -> None:
    with patch("app.main.get_engine", side_effect=OSError("base injoignable (simulation)")) as engine:
        health = client.get(f"{API}/health")
        assert engine.call_count == 0  # la liveness ne sollicite jamais la base
        ready = client.get(f"{API}/ready")
        assert engine.call_count == 1
    assert health.status_code == 200 and health.json() == {"status": "ok"}
    assert ready.status_code == 503 and ready.json() == {"status": "unavailable"}
    assert "simulation" not in ready.text


def test_readiness_non_prete_quand_la_base_refuse_puis_prete_apres_retablissement(
    client: TestClient, api: Api
) -> None:
    tenant = api.tenant(sites=("S1",))
    assert client.get(f"{API}/ready").status_code == 200
    with _captured_logs() as logs, _database_refusing_connections():
        ready = client.get(f"{API}/ready")
        assert ready.status_code == 503
        assert ready.json() == {"status": "unavailable"}
        _assert_no_internal_details(ready.text)
        # La liveness reste verte : le processus n'est pas à redémarrer pour une panne de base.
        assert client.get(f"{API}/health").status_code == 200
        # Une requête métier authentifiée échoue proprement : corps normalisé, sans trace ni cible SQL.
        me = client.get(f"{API}/me", headers=tenant.admin.headers)
        assert me.status_code >= 500
        assert set(me.json()) == ERROR_KEYS
        _assert_no_internal_details(me.text)
    # Rétablissement : sans redémarrer l'API, la préparation et les requêtes métier repassent au vert.
    assert client.get(f"{API}/ready").status_code == 200
    assert client.get(f"{API}/me", headers=tenant.admin.headers).status_code == 200
    token = tenant.admin.headers["Authorization"].removeprefix("Bearer ")
    journal = logs.getvalue()
    assert "database_error" in journal
    for secret in [*_secrets(), token, "Bearer "]:
        assert secret not in journal


def test_reconnexion_apres_coupure_de_toutes_les_connexions_applicatives(
    client: TestClient, api: Api
) -> None:
    """Équivalent d'un redémarrage PostgreSQL vu de l'API : le pool écarte les connexions mortes."""
    tenant = api.tenant(sites=("S1",))
    assert client.get(f"{API}/ready").status_code == 200
    # Plusieurs connexions inactives dans le pool, toutes coupées côté serveur.
    with get_engine().connect() as a, get_engine().connect() as b:
        a.execute(text("SELECT 1"))
        b.execute(text("SELECT 1"))
    assert _terminate_app_backends() >= 2
    assert client.get(f"{API}/ready").status_code == 200
    assert client.get(f"{API}/me", headers=tenant.admin.headers).status_code == 200


@contextmanager
def _mute_postgresql() -> Iterator[socket.socket]:
    """Serveur TCP local qui accepte la connexion sans jamais répondre (PostgreSQL bloqué)."""
    mute = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    mute.bind(("127.0.0.1", 0))
    mute.listen(16)  # la poignée TCP aboutit dans la file, aucune réponse PostgreSQL n'est émise
    try:
        with _database_settings(MF_DB_HOST="127.0.0.1", MF_DB_PORT=str(mute.getsockname()[1])):
            yield mute
    finally:
        mute.close()


def _bounded_call(mute: socket.socket, call: Callable[[], Any]) -> tuple[Any, float]:
    """Exécute ``call`` dans un thread ; échoue s'il ne rend pas la main dans le budget de la sonde."""
    outcome: dict[str, Any] = {}

    def run() -> None:
        started = time.monotonic()
        try:
            outcome["result"] = call()
        except Exception as exc:  # noqa: BLE001 — l'exception est le résultat observé
            outcome["result"] = exc
        outcome["elapsed"] = time.monotonic() - started

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(PROBE_BUDGET_SECONDS + 3)
    finished_in_time = not worker.is_alive()
    mute.close()  # débloque l'appel s'il attend encore
    worker.join(30)
    assert finished_in_time, "l'appel ne rend pas la main dans le budget de la sonde"
    assert outcome["elapsed"] < PROBE_BUDGET_SECONDS
    return outcome["result"], outcome["elapsed"]


def test_readiness_bornee_quand_postgresql_ne_repond_pas() -> None:
    """Défaut reproduit sur cedd11c : sans connect_timeout, psycopg attend 130 s par défaut.

    La sonde (12 s) concluait alors à une panne réseau, et chaque requête immobilisait un thread du
    serveur pendant plus de deux minutes au lieu d'échouer vite.
    """
    with _mute_postgresql() as mute:
        from app.main import create_app

        probe_client = TestClient(create_app())  # sans lifespan : pas de contrôle de rôle au démarrage
        response, _ = _bounded_call(mute, lambda: probe_client.get(f"{API}/ready"))
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_compteurs_d_authentification_bornes_quand_postgresql_ne_repond_pas() -> None:
    """Défaut reproduit sur cedd11c : le pool des compteurs de limitation n'avait pas de connect_timeout."""
    from app.core import ratelimit

    ratelimit._limiter_engine.cache_clear()
    try:
        with _mute_postgresql() as mute:

            def connect() -> None:
                with ratelimit._limiter_engine().connect() as conn:
                    conn.execute(text("SELECT 1"))

            error, _ = _bounded_call(mute, connect)
        assert isinstance(error, OperationalError)
    finally:
        ratelimit._limiter_engine().dispose()
        ratelimit._limiter_engine.cache_clear()


# ---------------------------------------------------------------------------------------------
# Délais d'expiration et pool
# ---------------------------------------------------------------------------------------------


def test_delais_sql_et_pool_existent_et_sont_bornes() -> None:
    """Défaut reproduit sur cedd11c : statement_timeout valait 0 (illimité) sur le moteur applicatif.

    Règle ST-85 (docs/STRATEGIE_QUALITE_CI.md) : aucune requête ne tient une connexion sans limite.
    """
    with get_engine().connect() as conn:
        statement = _duration_ms(conn.execute(text("SHOW statement_timeout")).scalar_one())
        lock = _duration_ms(conn.execute(text("SHOW lock_timeout")).scalar_one())
    assert 0 < statement <= 60_000
    assert 0 < lock <= statement
    pool: Any = get_engine().pool
    assert 0 < pool.timeout() <= 30
    assert 0 < pool.size() + pool._max_overflow <= 50  # plafond par worker : pas de connexion illimitée


def test_pool_des_ecritures_detachees_borne_comme_le_moteur_applicatif() -> None:
    """Après fusion des lots 19 et 20 : le pool détaché (refus audités, quarantaine GPS) garde les mêmes
    délais bornés que le moteur applicatif (ST-85)."""
    from app.core import db

    session = db.new_detached_session()
    try:
        conn = session.connection()
        statement = _duration_ms(conn.execute(text("SHOW statement_timeout")).scalar_one())
        lock = _duration_ms(conn.execute(text("SHOW lock_timeout")).scalar_one())
        pool: Any = conn.engine.pool
    finally:
        session.rollback()
        session.close()
    assert 0 < statement <= 60_000
    assert 0 < lock <= statement
    assert 0 < pool.timeout() <= 30
    assert 0 < pool.size() + pool._max_overflow <= 10


def test_pool_des_ecritures_detachees_borne_quand_postgresql_ne_repond_pas() -> None:
    from app.core import db

    db._dispose_detached()
    try:
        with _mute_postgresql() as mute:

            def write() -> None:
                session = db.new_detached_session()
                try:
                    session.execute(text("SELECT 1"))
                finally:
                    session.close()

            error, _ = _bounded_call(mute, write)
        assert isinstance(error, OperationalError)
    finally:
        db._dispose_detached()


def test_requete_trop_longue_rend_503_reessayable_sans_detail() -> None:
    from app.main import create_app

    app: FastAPI = create_app()

    @app.get("/__test__/requete-lente")
    def slow() -> dict[str, str]:
        with new_session() as db:
            db.execute(text("SET LOCAL statement_timeout = '50ms'"))
            db.execute(text("SELECT pg_sleep(2)"))
        return {"status": "inattendu"}

    with _captured_logs() as logs:
        resp = TestClient(app, raise_server_exceptions=False).get("/__test__/requete-lente")
    assert resp.status_code == 503
    assert resp.json()["code"] == "SERVICE_BUSY"
    assert resp.headers["retry-after"] == "2"
    _assert_no_internal_details(resp.text)
    entries = [json.loads(line) for line in logs.getvalue().splitlines()]
    (entry,) = [e for e in entries if e["event"] == "database_error"]
    assert entry["sqlstate"] == "57014"
    assert "pg_sleep" not in logs.getvalue()


# ---------------------------------------------------------------------------------------------
# Erreurs 5xx et journaux
# ---------------------------------------------------------------------------------------------


def test_erreur_inattendue_5xx_sans_trace_ni_entete_authorization_dans_les_journaux() -> None:
    from app.main import create_app

    app: FastAPI = create_app()
    token = f"jeton-fictif-{uuid.uuid4().hex}"

    @app.get("/__test__/panne")
    def boom() -> None:
        raise RuntimeError("panne simulée sans donnée sensible")

    with _captured_logs() as logs:
        resp = TestClient(app, raise_server_exceptions=False).get(
            "/__test__/panne", headers={"Authorization": f"Bearer {token}", "Cookie": f"mf_refresh={token}"}
        )
    assert resp.status_code == 500
    assert resp.json()["code"] == "INTERNAL_ERROR"
    assert set(resp.json()) == ERROR_KEYS
    assert "panne simulée" not in resp.text
    _assert_no_internal_details(resp.text)
    journal = logs.getvalue()
    assert "unhandled_error" in journal  # la trace reste disponible pour l'exploitant, côté journaux
    assert token not in journal and "Bearer " not in journal and "authorization" not in journal.lower()


def test_parcours_authentifie_sans_mot_de_passe_ni_jeton_dans_les_journaux(
    client: TestClient, api: Api
) -> None:
    with _captured_logs() as logs:
        tenant = api.tenant(sites=("S1",))
        token = tenant.admin.headers["Authorization"].removeprefix("Bearer ")
        assert client.get(f"{API}/me", headers=tenant.admin.headers).status_code == 200
        failed = client.post(
            f"{API}/auth/login",
            json={"workspace_code": tenant.code, "email": tenant.admin.email, "password": "Mauvais-Fictif-1"},
        )
        assert failed.status_code == 401
        invalid = {"Authorization": "Bearer jeton.invalide.fictif"}
        assert client.get(f"{API}/me", headers=invalid).status_code == 401
    journal = logs.getvalue()
    for secret in [*_secrets(), token, "Mauvais-Fictif-1", "jeton.invalide.fictif", "Bearer "]:
        assert secret not in journal


# ---------------------------------------------------------------------------------------------
# LISTEN/NOTIFY (SSE GPS)
# ---------------------------------------------------------------------------------------------


def test_listener_sse_reprend_apres_coupure_de_sa_connexion_postgresql() -> None:
    """Connexion LISTEN tuée côté serveur en cours de flux : réveil de rattrapage, reconnexion, livraison."""

    def listener_pids() -> set[int]:
        with psycopg.connect(_app_dsn(), autocommit=True) as conn:
            rows = conn.execute(
                "SELECT pid FROM pg_stat_activity WHERE datname = current_database()"
                " AND usename = current_user AND query ILIKE 'LISTEN %' AND pid <> pg_backend_pid()"
            ).fetchall()
        return {int(r[0]) for r in rows}

    def send(tenant_id: uuid.UUID) -> None:
        with new_session() as session:
            notify_gps_position(session, tenant_id)
            session.commit()

    async def scenario() -> None:
        tenant = uuid.uuid4()
        hub = GpsNotificationHub()
        with (
            patch("app.fleet.gps_notification_listener.listener_retry_seconds", return_value=0.05),
            _captured_logs() as logs,
        ):
            async with hub.subscribe(tenant) as events:
                await asyncio.wait_for(events.get(), timeout=5)  # LISTEN actif
                before = await asyncio.to_thread(listener_pids)
                assert before
                assert await asyncio.to_thread(_terminate_app_backends, sorted(before)) == len(before)
                # Réveil de rattrapage : chaque abonné relit son snapshot sous RLS.
                await asyncio.wait_for(events.get(), timeout=5)
                deadline = time.monotonic() + 10
                while True:
                    current = await asyncio.to_thread(listener_pids)
                    if current - before:
                        break
                    assert time.monotonic() < deadline, "LISTEN non rétabli"
                    await asyncio.sleep(0.05)
                while not events.empty():
                    events.get_nowait()
                await asyncio.to_thread(send, tenant)
                await asyncio.wait_for(events.get(), timeout=5)
            assert hub._task is None
        journal = logs.getvalue()
        assert "GPS notification listener indisponible" in journal
        for secret in _secrets():
            assert secret not in journal

    asyncio.run(scenario())


@pytest.mark.parametrize("failures", [1, 2, 5, 50])
def test_attente_de_reconnexion_listener_bornee(failures: int) -> None:
    from app.fleet.gps_notification_listener import listener_retry_seconds

    assert 1 <= listener_retry_seconds(failures) <= 30
