"""Issue #532 : le mécanisme staging-reset prouvé sur base isolée (minefleet_test).

Refus fermés (production, code de confirmation), effacement intégral vérifié table par
table, référentiels et politiques RLS intacts, re-bootstrap PLATFORM_ADMIN réel et refus
du double bootstrap. Le test d'effacement tourne en DERNIER du fichier : il vide les
données métier de la base de test ; chaque autre fichier de la suite recrée ses propres
tenants (aucune dépendance d'ordre inter-fichiers).
"""

import hashlib
import json
import uuid

import pytest
from sqlalchemy import create_engine, text

from app.cli import create_platform_admin
from app.core.config import get_settings
from app.core.errors import AppError
from app.staging_reset import (
    KEEP_TABLES,
    _relax_rls,
    _restore_rls,
    apply_staging_reset,
    plan_staging_reset,
    run_staging_reset,
)
from tests.conftest import PASSWORD, PLATFORM_EMAIL

INSERT_TABLES = (
    "public.tenant",
    "public.user_account",
    "public.user_role_assignment",
    "public.auth_session",
    "public.audit_event",
    "app.auth_failure_bucket",
)


@pytest.fixture(scope="module")
def owner_engine():
    settings = get_settings()
    engine = create_engine(settings.database_url(owner=True), pool_size=1, max_overflow=0)
    yield engine
    engine.dispose()


def _insert_minimal_business(engine) -> uuid.UUID:
    """Un tenant, un utilisateur actif, une affectation, une session ouverte, un audit, un bucket
    d'échec : exactement la classe de données que le reset doit effacer sans trace. Les INSERT
    d'un propriétaire exigent le même relâchement RLS mesuré que l'effacement lui-même."""
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    label = f"Staging Reset Test {uuid.uuid4().hex[:8]}"  # legal_name_norm est unique
    with engine.begin() as conn:
        states = _relax_rls(conn, INSERT_TABLES)
        conn.execute(
            text(
                "INSERT INTO public.tenant (tenant_id, code, kind, legal_name, display_name)"
                " VALUES (:t, :c, 'CUSTOMER', :l, :l)"
            ),
            {"t": tenant_id, "c": f"sr-{uuid.uuid4().hex[:8]}", "l": label},
        )
        conn.execute(
            text(
                "INSERT INTO public.user_account (tenant_id, user_account_id, email, display_name, status)"
                " VALUES (:t, :u, :e, 'Responsable Reset', 'ACTIVE')"
            ),
            {"t": tenant_id, "u": user_id, "e": f"sr-{uuid.uuid4().hex[:8]}@example.com"},
        )
        conn.execute(
            text(
                "INSERT INTO public.user_role_assignment"
                " (tenant_id, tenant_kind, user_account_id, role_code, scope_type, granted_by)"
                " VALUES (:t, 'CUSTOMER', :u, 'TENANT_ADMIN', 'TENANT', :u)"
            ),
            {"t": tenant_id, "u": user_id},
        )
        conn.execute(
            text(
                "INSERT INTO public.auth_session"
                " (tenant_id, user_account_id, refresh_hash_current, expires_at, amr)"
                " VALUES (:t, :u, :h, now() + interval '7 days', '{pwd,otp}')"
            ),
            {"t": tenant_id, "u": user_id, "h": hashlib.sha256(tenant_id.bytes).digest()},
        )
        conn.execute(
            text(
                "INSERT INTO public.audit_event"
                " (tenant_id, actor_kind, actor_user_id, action, entity_type, entity_id, outcome)"
                " VALUES (:t, 'USER', :u, 'test.staging_reset', 'user_account', :u, 'SUCCESS')"
            ),
            {"t": tenant_id, "u": user_id},
        )
        conn.execute(
            text(
                "INSERT INTO app.auth_failure_bucket (namespace, key_hash, failures, expires_at)"
                " VALUES ('login', :k, ARRAY[now()], now() + interval '1 day')"
            ),
            {"k": hashlib.sha256(user_id.bytes).hexdigest()},
        )
        _restore_rls(conn, states)
    return tenant_id


def test_plan_ferme_et_code_reproductible(owner_engine):
    """Classification complète : métier/comptes/sessions/GPS/audit effacés, référentiels conservés,
    AUCUNE table non classée, code de confirmation dérivé de la cible et du volume."""
    plan = plan_staging_reset(owner_engine)
    assert "public.user_account" in plan.to_delete
    assert "public.auth_session" in plan.to_delete
    assert "public.audit_event" in plan.to_delete
    assert "app.auth_failure_bucket" in plan.to_delete
    assert set(plan.to_keep) == KEEP_TABLES
    assert plan.unclassified == ()
    recomputed = (
        hashlib.sha256(f"{plan.db_name}|{len(plan.to_delete)}|{sum(plan.row_counts.values())}".encode())
        .hexdigest()[:8]
        .upper()
    )
    assert plan.confirmation_code == recomputed


def test_plan_n_ecrit_rien(owner_engine):
    """Après un plan, les données et les politiques RLS sont exactement comme avant."""
    _insert_minimal_business(owner_engine)
    before = plan_staging_reset(owner_engine)
    again = plan_staging_reset(owner_engine)
    assert before.row_counts == again.row_counts
    assert before.confirmation_code == again.confirmation_code
    # app.auth_failure_bucket n'a volontairement pas de RLS tenant (table globale de sécurité).
    with owner_engine.begin() as conn:
        forced = dict(
            conn.execute(
                text(
                    "SELECT c.relname, c.relforcerowsecurity FROM pg_class c"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname || '.' || c.relname = ANY(:tables)"
                ),
                {"tables": [t for t in INSERT_TABLES if t != "app.auth_failure_bucket"]},
            ).all()
        )
    assert all(forced.values()), forced


def test_refus_sans_code_mauvais_code_et_base_intacte(owner_engine):
    tenant_id = _insert_minimal_business(owner_engine)
    plan = plan_staging_reset(owner_engine)
    with owner_engine.begin() as conn:
        # L'API lève AVANT tout DELETE : le caller annule la transaction entière (les ALTER de
        # relâchement RLS sont transactionnels et disparaissent avec elle) — comme le CLI,
        # qui ne capture pas l'exception et laisse engine.begin rollbacker.
        for bad in (None, "00000000"):
            with pytest.raises(AppError) as ctx:
                apply_staging_reset(conn, bad)
            assert ctx.value.code == "STAGING_RESET_CONFIRMATION_MISMATCH"
        conn.rollback()
    after = plan_staging_reset(owner_engine)
    assert after.row_counts["public.user_account"] == plan.row_counts["public.user_account"]
    # La lecture du survivant passe par le même relâchement RLS mesuré : un propriétaire sans
    # contexte tenant est sinon soumis au refus par défaut (et verrait 0 ligne).
    with owner_engine.begin() as conn:
        states = _relax_rls(conn, ("public.tenant",))
        survivor = conn.execute(
            text("SELECT count(*) FROM public.tenant WHERE tenant_id = :t"), {"t": tenant_id}
        ).scalar_one()
        _restore_rls(conn, states)
    assert survivor == 1


def test_refus_env_production(tmp_path):
    """Le garde le plus important : MF_ENV=production refuse avant toute connexion."""
    production = get_settings().model_copy(update={"env": "production"})
    ret = run_staging_reset(apply=True, confirm="N'IMPORTE", settings=production, log_dir=tmp_path)
    assert ret == 3
    journals = list(tmp_path.glob("staging-reset-*.json"))
    assert journals and json.loads(journals[0].read_text())["outcome"] == "REFUSED_PRODUCTION"


def test_effacement_integral_puis_rebootstrap_platform(owner_engine, tmp_path, api):
    """`api` est la batterie session-scope : après le reset, son jeton plateforme en cache
    référence une session effacée — on invalide le cache pour que les tests suivants relogin."""
    _insert_minimal_business(owner_engine)
    plan = plan_staging_reset(owner_engine)
    ret = run_staging_reset(apply=True, confirm=plan.confirmation_code, log_dir=tmp_path)
    assert ret == 0
    # Toutes les cibles sont vides — métier, comptes, sessions, jetons, GPS, audit, buckets —
    # sauf le squelette d'identité plateforme (tenant PLATFORM, conservé pour le re-bootstrap).
    after = plan_staging_reset(owner_engine)
    assert after.row_counts["public.tenant"] == 1
    assert all(n == 0 for t, n in after.row_counts.items() if t != "public.tenant"), {
        t: n for t, n in after.row_counts.items() if n > 0 and t != "public.tenant"
    }
    # Les référentiels, la version de schéma et les politiques RLS survivent : base fonctionnelle.
    with owner_engine.begin() as conn:
        assert conn.execute(text("SELECT count(*) FROM public.saas_plan")).scalar_one() > 0
        assert conn.execute(text("SELECT count(*) FROM public.role")).scalar_one() > 0
        assert conn.execute(text("SELECT count(*) FROM public.alembic_version")).scalar_one() == 1
        forced = dict(
            conn.execute(
                text(
                    "SELECT c.relname, c.relforcerowsecurity FROM pg_class c"
                    " JOIN pg_namespace n ON n.oid = c.relnamespace"
                    " WHERE n.nspname || '.' || c.relname = ANY(:tables)"
                ),
                {"tables": ["public.user_account", "public.auth_session", "public.audit_event"]},
            ).all()
        )
    assert all(forced.values()), forced
    # Re-bootstrap réel après reset (US-1.32) : le compte plateforme de SESSION de la batterie
    # (conftest) est recréé à l'identique — les tests suivants s'authentifient avec lui — puis le
    # double bootstrap est refusé, preuve que le système refuse un second admin actif.
    assert create_platform_admin(PLATFORM_EMAIL, "Admin Plateforme Fictif", PASSWORD) == 0
    assert create_platform_admin(PLATFORM_EMAIL, "Admin Plateforme Fictif", PASSWORD) != 0
    api._platform = None
    api._platform_at = 0.0
    # Le journal existe, décrit l'opération et ne contient aucune donnée de ligne.
    journal = json.loads(sorted(tmp_path.glob("staging-reset-*.json"))[-1].read_text())
    assert journal["outcome"] == "APPLIED"
    assert journal["target_db"] == plan.db_name
    blob = json.dumps(journal)
    assert "display_name" not in blob and "Responsable Reset" not in blob and "email" not in blob
