"""Accès base : moteur applicatif (rôle mf_app), sessions transactionnelles, métadonnées ORM."""

from collections.abc import Iterator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s__%(referred_table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None

# Délais bornés du moteur applicatif (ST-85, docs/ops/RUNBOOK_RESILIENCE.md). Valeurs techniques À VALIDER
# en recette sous charge réelle ; à déplacer dans Settings (config.py, fichier transversal) le cas échéant.
# Établissement de connexion : sans ce délai, psycopg attend 130 s un serveur muet ; la sonde /ready
# (12 s) conclut alors à une panne réseau et chaque requête immobilise un thread plus de deux minutes.
DB_CONNECT_TIMEOUT_SECONDS = 5
# Durée maximale d'une instruction SQL : au-delà, PostgreSQL l'annule (57014 → 503 SERVICE_BUSY).
# Aucune requête ne doit tenir une connexion sans limite (docs/STRATEGIE_QUALITE_CI.md).
DB_STATEMENT_TIMEOUT_MS = 30_000
# Attente d'une connexion libre du pool (défaut SQLAlchemy, rendu explicite et testé).
DB_POOL_TIMEOUT_SECONDS = 30


def get_engine() -> Engine:
    global _engine, _session_factory
    if _engine is None:
        settings = get_settings()
        _engine = create_engine(
            settings.database_url(),
            connect_args={
                # psycopg prépare les requêtes répétées ; après dix appels sur une connexion, PostgreSQL
                # peut figer un plan générique aveugle aux bornes de dates et à la sélectivité par
                # tenant : lectures IoT mesurées de 30 à 480 ms (docs/ops/P02C_IOT_SQL_MEASURES.md).
                # JIT coupé : la compilation, refaite à chaque appel, coûtait 3,5 s sur 3,9 s à la Tour de
                # contrôle pour 0,4 s de lecture (même document).
                "options": f"-c lock_timeout={settings.db_lock_timeout_ms}"
                f" -c statement_timeout={DB_STATEMENT_TIMEOUT_MS}"
                " -c plan_cache_mode=force_custom_plan -c jit=off",
                "connect_timeout": DB_CONNECT_TIMEOUT_SECONDS,
            },
            pool_timeout=DB_POOL_TIMEOUT_SECONDS,
            pool_pre_ping=True,
            hide_parameters=True,  # jamais de valeur (PII) dans les messages d'exception (SEC1B-01)
            pool_reset_on_return="rollback",
        )
        _session_factory = sessionmaker(bind=_engine, expire_on_commit=False, autoflush=True)
    return _engine


def new_session() -> Session:
    get_engine()
    assert _session_factory is not None
    return _session_factory()


def get_db() -> Iterator[Session]:
    """Une session par requête. Les services valident explicitement (commit) ; sinon rollback."""
    session = new_session()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


def dispose_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
