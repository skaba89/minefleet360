"""Mécanisme staging-reset : effacement intégral des données métier et comptes d'un STAGING (issue #532).

Garanties demandées :
- refuse production (jamais d'effacement hors staging) ;
- mode ``plan`` par défaut : aucune écriture durable (transaction annulée après lecture) ;
- ``apply`` à double confirmation : ``--confirm`` doit répéter le code affiché par le plan,
  dérivé du nom de la base, du nombre de tables cibles et du volume de lignes (changer de
  cible ou de volume entre plan et apply invalide le code) ;
- une seule transaction contrôlée : vérifications fermées avant commit, échec = rollback ;
- journal JSONL local sans secrets (aucune donnée de ligne) ;
- jamais : DROP DATABASE, ``down -v``, TRUNCATE CASCADE global, suppression de volume.

RLS (pattern de la purge GPS, migration 0056) : les politiques ``tenant_isolation`` sont
``TO mf_app`` avec ``FORCE ROW LEVEL SECURITY`` — le propriétaire est sinon soumis au
refus par défaut. Chaque effacement relâche ``FORCE`` le temps de la transaction (état
mesuré avant, restauré et **revérifié** après), comme le fait ``app.purge_gps_positions`` :
« le propriétaire n'est pas soumis à la RLS forcée ici : la purge porte sur tous les
tenants ». Exécution avec MF_OWNER_PASSWORD (propriétaire du schéma, comme les migrations).

Classification fermée (échec si une table n'est classable ni par règle ni par liste) :
- EFFACER : toute table BASE TABLE (public/app) portant ``tenant_id`` — métier, comptes,
  sessions, jetons, GPS, audit — plus les tables globales de sécurité listées ci-dessous ;
- CONSERVER : référentiels et marqueurs de schéma (KEEP_TABLES).
"""

import hashlib
import json
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql.elements import quoted_name

from app.core.clock import Clock, SystemClock
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.tenancy import PLATFORM_TENANT_ID

TARGET_SCHEMAS = ("public", "app")

# Référentiels et marqueurs de schéma : ils rendent la base fonctionnelle après reset.
KEEP_TABLES = frozenset(
    {
        "public.alembic_version",
        "public.spatial_ref_sys",
        "public.role",
        "public.role_allowed_scope",
        "public.saas_plan",
        "public.license_category_ref",
        "public.vehicle_category_template",
        "public.vehicle_category_document_template",
        "public.vehicle_category_template_license",
        "public.billing_invoice_sequence",
    }
)

# Tables applicatives globales sans tenant_id qui ne sont pas des référentiels : à vider.
DELETE_GLOBAL_TABLES = frozenset({"app.auth_failure_bucket"})


@dataclass(frozen=True)
class StagingResetPlan:
    """Classification fermée d'une cible, plus le volume à effacer et son code de confirmation."""

    db_name: str
    to_delete: tuple[str, ...]
    to_keep: tuple[str, ...]
    unclassified: tuple[str, ...]
    row_counts: dict[str, int]
    confirmation_code: str


def _qualified(schema: str, name: str) -> str:
    return f"{schema}.{name}"


def _split(qualified: str) -> tuple[str, str]:
    schema, name = qualified.split(".", 1)
    return schema, name


def _count(conn: Connection, qualified: str) -> int:
    """Compte les lignes d'une table qualifiée. ``qualified`` provient d'information_schema.tables
    (jamais d'une entrée utilisateur) ; quoted_name neutralise les identifiants particuliers.
    À n'appeler que pendant que la RLS de la table est relâchée (sinon refus par défaut)."""
    schema, name = _split(qualified)
    sql = text(f"SELECT count(*) FROM {quoted_name(schema, True)}.{quoted_name(name, True)}")  # noqa: S608
    return int(conn.execute(sql).scalar_one())


def _relax_rls(conn: Connection, tables: tuple[str, ...]) -> dict[str, tuple[bool, bool]]:
    """Mesure (rowsecurity, forcerowsecurity) puis retire FORCE : le propriétaire bypass alors
    les politiques (pattern migration 0056). Les états mesurés servent à la restauration exacte."""
    states: dict[str, tuple[bool, bool]] = {}
    for qualified in tables:
        schema, name = _split(qualified)
        relrowsecurity, relforcerowsecurity = conn.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:qualified)"
            ),
            {"qualified": qualified},
        ).one()
        states[qualified] = (bool(relrowsecurity), bool(relforcerowsecurity))
        if relforcerowsecurity:
            alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(name, True)}"
            conn.execute(text(f"{alter} NO FORCE ROW LEVEL SECURITY"))
    return states


def _restore_rls(conn: Connection, states: dict[str, tuple[bool, bool]]) -> None:
    """Restaure exactement les états mesurés et les revérifie (échec fermé si dérive)."""
    for qualified, (rowsecurity, forcerowsecurity) in states.items():
        schema, name = _split(qualified)
        alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(name, True)}"
        if rowsecurity and forcerowsecurity:
            conn.execute(text(f"{alter} FORCE ROW LEVEL SECURITY"))
        if not rowsecurity:
            conn.execute(text(f"{alter} DISABLE ROW LEVEL SECURITY"))
        now_row, now_force = conn.execute(
            text(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:qualified)"
            ),
            {"qualified": qualified},
        ).one()
        if (bool(now_row), bool(now_force)) != (rowsecurity, forcerowsecurity):
            raise AppError("STAGING_RESET_KEEP_MODIFIED", details={"table": qualified})


# Fonctions de garde-fou d'immutabilité : triggers append-only/no-delete/no-truncate posés
# sur toutes les tables de preuves (audit, fuel, HSE, missions, pesées, atelier…).
# Familles de garde-fous d'immutabilité, reconnues par motif de nom de fonction de trigger :
# tg_append_only, tg_gps_position_append_only, tg_hse_template_immutable,
# tg_idempotency_transition… (les *_guard et tg_touch ne bloquent pas le DELETE).
PROTECTION_FUNCTIONS_PATTERN = r"(append_only|immutable|no_delete|no_truncate|transition)"


def _relax_append_only(conn: Connection, targets: tuple[str, ...]) -> dict[str, dict[str, bool]]:
    """Désactive les triggers de protection (mesurés) sur les cibles, le temps de la
    transaction — restaurés et revérifiés après. `states[table][trigger] = était_actif`."""
    rows = conn.execute(
        text(
            "SELECT n.nspname || '.' || c.relname AS qualified, t.tgname, t.tgenabled FROM pg_trigger t"
            " JOIN pg_proc p ON p.oid = t.tgfoid"
            " JOIN pg_class c ON c.oid = t.tgrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " WHERE p.proname ~ :pattern AND NOT t.tgisinternal"
            " AND n.nspname || '.' || c.relname = ANY(:targets)"
        ),
        {"pattern": PROTECTION_FUNCTIONS_PATTERN, "targets": list(targets)},
    ).all()
    states: dict[str, dict[str, bool]] = {}
    for qualified, trigger, enabled in rows:
        states.setdefault(qualified, {})[trigger] = enabled != "D"
        if enabled != "D":
            schema, name = _split(qualified)
            alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(name, True)}"
            conn.execute(text(f"{alter} DISABLE TRIGGER {quoted_name(trigger, False)}"))
    return states


def _restore_append_only(conn: Connection, states: dict[str, dict[str, bool]]) -> None:
    """Restaure l'état des garde-fous et le revérifie (échec fermé si dérive)."""
    for qualified, triggers in states.items():
        schema, name = _split(qualified)
        alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(name, True)}"
        now_enabled = {}
        for trigger, was_enabled in triggers.items():
            if was_enabled:
                conn.execute(text(f"{alter} ENABLE TRIGGER {quoted_name(trigger, False)}"))
            now_enabled[trigger] = conn.execute(
                text(
                    "SELECT t.tgenabled FROM pg_trigger t WHERE t.tgrelid = to_regclass(:qualified)"
                    " AND t.tgname = :trigger"
                ),
                {"qualified": qualified, "trigger": trigger},
            ).scalar_one()
        if {t: (e != "D") for t, e in now_enabled.items()} != triggers:
            raise AppError("STAGING_RESET_KEEP_MODIFIED", details={"table": qualified})


def _relax_foreign_keys(conn: Connection, tables: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """FK impliquant le bloc résiduel (cycles fermés : report ↔ revision, node ↔ segment via
    origin/destination + closure, vehicle_category ↔ allowed_category…) : mesurées puis
    supprimées le temps de la transaction, re-créées et revérifiées après.

    Les noms sont reconstruits via pg_namespace/pg_class : ``oid::regclass::text`` omet le
    préfixe du schéma par défaut et les comparaisons qualifiées ne matcheraient rien."""
    rows = conn.execute(
        text(
            "SELECT n.nspname || '.' || c.relname, con.conname, pg_get_constraintdef(con.oid)"
            " FROM pg_constraint con"
            " JOIN pg_class c ON c.oid = con.conrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " JOIN pg_class cf ON cf.oid = con.confrelid"
            " JOIN pg_namespace nf ON nf.oid = cf.relnamespace"
            " WHERE con.contype = 'f'"
            " AND con.conparentid = 0 AND c.relispartition = false"
            " AND (n.nspname || '.' || c.relname = ANY(:tables)"
            " OR nf.nspname || '.' || cf.relname = ANY(:tables))"
        ),
        {"tables": list(tables)},
    ).all()
    for qualified, name, _defn in rows:
        schema, tbl = _split(qualified)
        alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(tbl, True)}"
        conn.execute(text(f"{alter} DROP CONSTRAINT {quoted_name(name, False)}"))
    return [(q, n, d) for q, n, d in rows]


def _restore_foreign_keys(
    conn: Connection, dropped: list[tuple[str, str, str]], block: tuple[str, ...]
) -> None:
    """Re-crée les FK suspendues (les tables du bloc sont vides : validation immédiate) puis
    revérifie : la même requête que la collecte, posée sur le BLOC initial (pas sur le
    sur-ensemble owner∪cible, qui avalerait les FK voisines des référentiels), comparée en
    ensembles exacts (échec fermé si dérive)."""
    for qualified, name, defn in dropped:
        schema, tbl = _split(qualified)
        alter = f"ALTER TABLE {quoted_name(schema, True)}.{quoted_name(tbl, True)}"
        conn.execute(text(f"{alter} ADD CONSTRAINT {quoted_name(name, False)} {defn}"))
    rows = conn.execute(
        text(
            "SELECT n.nspname || '.' || c.relname, con.conname, pg_get_constraintdef(con.oid)"
            " FROM pg_constraint con"
            " JOIN pg_class c ON c.oid = con.conrelid"
            " JOIN pg_namespace n ON n.oid = c.relnamespace"
            " JOIN pg_class cf ON cf.oid = con.confrelid"
            " JOIN pg_namespace nf ON nf.oid = cf.relnamespace"
            " WHERE con.contype = 'f'"
            " AND con.conparentid = 0 AND c.relispartition = false"
            " AND (n.nspname || '.' || c.relname = ANY(:tables)"
            " OR nf.nspname || '.' || cf.relname = ANY(:tables))"
        ),
        {"tables": list(block)},
    ).all()
    if {(q, n) for q, n, _ in rows} != {(q, n) for q, n, _ in dropped}:
        raise AppError(
            "STAGING_RESET_KEEP_MODIFIED",
            details={"contraintes": {"attendues": len(dropped), "trouvées": len(rows)}},
        )


def _structure(conn: Connection) -> tuple[list[str], list[str]]:
    """Lit la structure (aucun count, la RLS n'intervient pas) et classe fermée."""
    rows = conn.execute(
        text(
            """
            SELECT t.table_schema, t.table_name,
                   EXISTS (
                       SELECT 1 FROM information_schema.columns c
                       WHERE c.table_schema = t.table_schema
                         AND c.table_name = t.table_name
                         AND c.column_name = 'tenant_id'
                   ) AS has_tenant
            FROM information_schema.tables t
            WHERE t.table_schema = ANY(:schemas) AND t.table_type = 'BASE TABLE'
            ORDER BY t.table_schema, t.table_name
            """
        ),
        {"schemas": list(TARGET_SCHEMAS)},
    ).all()
    to_delete: list[str] = []
    to_keep: list[str] = []
    for schema, name, has_tenant in rows:
        qualified = _qualified(schema, name)
        if has_tenant or qualified in DELETE_GLOBAL_TABLES:
            to_delete.append(qualified)
        elif qualified in KEEP_TABLES:
            to_keep.append(qualified)
        else:
            # Fail closed : une nouvelle table de schéma doit être classée explicitement.
            raise AppError("STAGING_RESET_UNCLASSIFIED", details={"tables": [qualified]})
    return to_delete, to_keep


def _plan_from(conn: Connection, to_delete: list[str], to_keep: list[str]) -> StagingResetPlan:
    """Compte (RLS relâchée requise) et dérive le code de confirmation de la cible et du volume."""
    counts = {qualified: _count(conn, qualified) for qualified in to_delete}
    db_name = conn.execute(text("SELECT current_database()")).scalar_one()
    volume = sum(counts.values())
    code = hashlib.sha256(f"{db_name}|{len(to_delete)}|{volume}".encode()).hexdigest()[:8].upper()
    return StagingResetPlan(
        db_name=db_name,
        to_delete=tuple(to_delete),
        to_keep=tuple(to_keep),
        unclassified=(),
        row_counts=counts,
        confirmation_code=code,
    )


def _delete_order(conn: Connection, targets: tuple[str, ...]) -> list[str]:
    """Ordre de suppression : chaque enfant précède le parent qu'il référence (Kahn sur le graphe
    enfant→parent : sort d'abord la table dont tous les référenceurs cibles sont déjà partis).
    Auto-références ignorées, cycles résiduels débloqués puis résolus par passes répétées."""
    edges = conn.execute(
        text(
            """
            SELECT cn.nspname || '.' || cr.relname AS child,
                   pf.nspname || '.' || pr.relname AS parent
            FROM pg_constraint con
            JOIN pg_class cr ON cr.oid = con.conrelid
            JOIN pg_namespace cn ON cn.oid = cr.relnamespace
            JOIN pg_class pr ON pr.oid = con.confrelid
            JOIN pg_namespace pf ON pf.oid = pr.relnamespace
            WHERE con.contype = 'f'
              AND cn.nspname = ANY(:schemas)
              AND pf.nspname = ANY(:schemas)
              AND con.conrelid <> con.confrelid
            """
        ),
        {"schemas": list(TARGET_SCHEMAS)},
    ).all()
    targets_set = set(targets)
    pending: dict[str, set[str]] = {t: set() for t in targets}
    for child, parent in edges:
        # regclass est déjà qualifié (« public.user_account ») ; auto-références ignorées.
        if child in targets_set and parent in targets_set and child != parent:
            pending[parent].add(child)  # le parent attend la suppression de chacun de ses enfants
    order: list[str] = []
    while pending:
        ready = sorted(t for t, children in pending.items() if not children)
        if not ready:
            # Cycle entre cibles : on débloque une table arbitraire ; les passes répétées de
            # DELETE terminent le travail ou le mécanisme échoue fermé (PROGRESS_STALLED).
            ready = [sorted(pending)[0]]
        for table in ready:
            order.append(table)
            pending.pop(table)
        for table in ready:
            for children in pending.values():
                children.discard(table)
    return order


def _delete_passes(conn: Connection, order: list[str]) -> tuple[int, int]:
    """DELETE dans l'ordre enfant→parent, passes répétées (borne 12 : profondeur FK). Chaque
    DELETE est isolé par un SAVEPOINT : une violation FK (cycle réel, enfants restants) retente
    à la passe suivante au lieu d'avorter la transaction. Retourne (lignes supprimées, passes).
    Exception : le squelette d'identité plateforme (tenant PLATFORM_TENANT_ID, créé par migration)
    survit à l'effacement — le re-bootstrap du compte s'y rattache."""
    deleted_rows = 0
    passes = 0
    # Borne 200 : le graphe réel contient des cycles de tables (tenant ← user_account ←
    # readiness_report ← route_revision ← node ← segment ← road_restriction ← …) et des
    # chaînes de lignes longues ; chaque passe retire les lignes devenues feuilles, la
    # convergence est progressée à chaque passe et échoue fermée si elle s'arrête (STALLED).
    for _ in range(200):
        passes += 1
        progressed = 0
        for qualified in order:
            schema, name = _split(qualified)
            # qualified vient d'information_schema (jamais d'une entrée utilisateur) ; quoted_name
            # neutralise les identifiants — la construction par f-string reste signalée par ruff.
            base = f"DELETE FROM {quoted_name(schema, True)}.{quoted_name(name, True)}"  # noqa: S608
            params: dict[str, object] | None = None
            if qualified == "public.tenant":
                sql = text(f"{base} WHERE tenant_id <> :platform")
                params = {"platform": PLATFORM_TENANT_ID}
            else:
                sql = text(base)
            nested = conn.begin_nested()
            try:
                progressed += conn.execute(sql, params or {}).rowcount or 0
                nested.commit()
            except IntegrityError:
                nested.rollback()  # référenceur pas encore parti : re-tentative à la passe suivante
        deleted_rows += progressed
        if progressed == 0:
            break
    return deleted_rows, passes


def plan_staging_reset(engine: Engine) -> StagingResetPlan:
    """Plan sans écriture durable : transaction annulée après lecture (le relâchement RLS,
    nécessaire aux counts, est annulé avec elle — DDL transactionnel)."""
    with engine.begin() as conn:
        to_delete, to_keep = _structure(conn)
        states = _relax_rls(conn, tuple(to_delete))
        try:
            plan = _plan_from(conn, to_delete, to_keep)
        finally:
            _restore_rls(conn, states)
        conn.rollback()
        return plan


def apply_staging_reset(conn: Connection, confirm: str | None) -> dict[str, object]:
    """Efface dans UNE transaction ouverte : relâchements mesurés (RLS forcée et append-only),
    classification recalculée, passes de DELETE, vérifications fermées (tout vide, référentiels
    intacts, garde-fous restaurés à l'identique), puis commit du caller — toute exception
    provoque le rollback complet (y compris les ALTER)."""
    to_delete, to_keep = _structure(conn)
    rls_states = _relax_rls(conn, tuple(to_delete))
    append_states = _relax_append_only(conn, tuple(to_delete))
    plan = _plan_from(conn, to_delete, to_keep)
    if confirm is None or confirm.strip().upper() != plan.confirmation_code:
        raise AppError(
            "STAGING_RESET_CONFIRMATION_MISMATCH",
            details={"attendu": plan.confirmation_code, "cible": plan.db_name},
        )
    keep_before = {qualified: _count(conn, qualified) for qualified in plan.to_keep}
    alembic_before = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()
    order = _delete_order(conn, plan.to_delete)
    deleted_rows, passes = _delete_passes(conn, order)
    # Attendus après effacement : tout vide, sauf le squelette d'identité plateforme conservé.
    expected: dict[str, int] = {"public.tenant": 1}
    leftover = {t: n for t, n in ((q, _count(conn, q)) for q in plan.to_delete) if n > expected.get(t, 0)}
    cycle_constraints_suspended = False
    if leftover:
        # Bloc résiduel fermé par des cycles de tables (aucun DELETE ordonnable sans déferrable) :
        # les FK du bloc sont suspendues le temps de la transaction (mesurées, re-créées et
        # revérifiées après), la re-passe DELETE épuise le bloc — jamais de TRUNCATE, jamais de
        # CASCADE, pas de DROP DATABASE ni de downgrade. Échec fermé si le bloc survit.
        block = tuple(sorted(leftover))
        dropped = _relax_foreign_keys(conn, block)
        extra, extra_passes = _delete_passes(conn, order)
        deleted_rows += extra
        passes += extra_passes
        _restore_foreign_keys(conn, dropped, block)
        cycle_constraints_suspended = bool(dropped)
        leftover = {t: n for t, n in ((q, _count(conn, q)) for q in plan.to_delete) if n > expected.get(t, 0)}
        if leftover:
            raise AppError("STAGING_RESET_PROGRESS_STALLED", details={"tables_restantes": leftover})
    for qualified, before in keep_before.items():
        if _count(conn, qualified) != before:
            raise AppError("STAGING_RESET_KEEP_MODIFIED", details={"table": qualified})
    alembic_after = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()
    if alembic_after != alembic_before:
        raise AppError("STAGING_RESET_KEEP_MODIFIED", details={"table": "public.alembic_version"})
    _restore_append_only(conn, append_states)
    _restore_rls(conn, rls_states)
    return {
        "deleted_rows": deleted_rows,
        "passes": passes,
        "tables_deleted": len(plan.to_delete),
        "cycle_constraints_suspended": cycle_constraints_suspended,
    }


def run_staging_reset(
    *,
    apply: bool,
    confirm: str | None,
    settings: Settings | None = None,
    log_dir: Path | None = None,
    clock: Clock | None = None,
) -> int:
    """Point d'entrée CLI : refuse production, plan par défaut, journal JSONL sans secrets.
    L'horodatage du journal passe par l'horloge injectable (règle d'architecture)."""
    settings = settings or get_settings()
    started = time.monotonic()
    now = (clock or SystemClock()).now()
    outcome = "ABORTED"
    plan: StagingResetPlan | None = None
    summary: dict[str, object] = {}
    if settings.env == "production":
        print("Refusé : staging-reset ne s'exécute jamais avec MF_ENV=production.", file=sys.stderr)
        _write_journal(
            log_dir or Path.cwd(),
            outcome="REFUSED_PRODUCTION",
            plan=None,
            summary=summary,
            duration_s=time.monotonic() - started,
            apply=apply,
            now=now,
        )
        return 3
    engine = create_engine(settings.database_url(owner=True), pool_size=1, max_overflow=0)
    try:
        plan = plan_staging_reset(engine)
        if not apply:
            kept = len(plan.to_keep)
            print(f"Cible : {plan.db_name} — {len(plan.to_delete)} table(s) à effacer, {kept} conservée(s).")
            print(f"Volume : {sum(plan.row_counts.values())} ligne(s) métier.")
            print("Tables conservées :", ", ".join(plan.to_keep))
            print(f"Code de confirmation : {plan.confirmation_code}")
            print("Sans --apply : rien n'a été écrit.")
            outcome = "PLAN"
            return 0
        with engine.begin() as conn:
            summary = apply_staging_reset(conn, confirm)
        outcome = "APPLIED"
        print(
            f"Effacement terminé : {summary['deleted_rows']} ligne(s), {summary['passes']} passe(s), "
            f"{summary['tables_deleted']} table(s) vidée(s). Référentiels, schéma et RLS intacts."
        )
        print("Re-bootstrap du compte plateforme : minefleet create-platform-admin --email … --name …")
        return 0
    except AppError as exc:
        print(f"Refusé ({exc.code}) : {exc.details}", file=sys.stderr)
        outcome = "REFUSED"
        return 2
    finally:
        engine.dispose()
        _write_journal(
            log_dir or Path.cwd(),
            outcome=outcome,
            plan=plan,
            summary=summary,
            duration_s=time.monotonic() - started,
            apply=apply,
            now=now,
        )


def _write_journal(
    directory: Path,
    *,
    outcome: str,
    plan: StagingResetPlan | None,
    summary: dict[str, object],
    duration_s: float,
    apply: bool,
    now: datetime,
) -> None:
    """Journal local sans secrets : structure de l'opération, jamais de données de lignes."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        payload = {
            "timestamp_utc": stamp,
            "command": "staging-reset",
            "apply": apply,
            "outcome": outcome,
            "target_db": plan.db_name if plan else None,
            "tables_to_delete": len(plan.to_delete) if plan else None,
            "tables_to_keep": len(plan.to_keep) if plan else None,
            "rows_deleted": summary.get("deleted_rows"),
            "passes": summary.get("passes"),
            "duration_ms": int(duration_s * 1000),
        }
        path = directory / f"staging-reset-{stamp}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Journal : {path}")
    except OSError as exc:
        print(f"Journal non écrit : {exc}", file=sys.stderr)
