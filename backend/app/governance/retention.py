"""Simulation de conservation des données (FINAL99 P7, lot 10) — LECTURE SEULE, aucune purge.

Ce module ne supprime, ne modifie et n'anonymise RIEN. Il compte, pour UNE société (contexte RLS
posé par l'appelant, rôle applicatif mf_app), les lignes qu'une politique de conservation FOURNIE EN
PARAMÈTRE rendrait éligibles, et celles qui resteraient protégées avec leur motif :

- ``audit`` : journal d'audit chaîné (``prev_hash``/``row_hash``), jamais purgé par ce chemin ;
- ``append_only`` : table protégée par un déclencheur d'ajout seul sans chemin de purge dédié ;
- ``foreign_key:<table>`` : ligne référencée par une clé étrangère ``ON DELETE RESTRICT`` ;
- ``exception:<code>`` : exception métier de conservation (alerte ou incident ouvert, etc.).

Aucune durée n'est approuvée : la politique est un paramètre explicite de simulation (ni réglage
``config.py`` ni table). Une catégorie absente de la politique est rapportée « NON CONFIGURÉE »,
jamais « rien à purger ». Les garde-fous d'exécution (transaction ``READ ONLY`` vérifiée, contexte
tenant vérifié, aucun identifiant de transaction d'écriture attribué) sont contrôlés ici même, et le
rapport le dit. Voir docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md §6 à §9.

Le SQL ci-dessous est entièrement statique : aucune valeur fournie par l'utilisateur n'est
interpolée, les dates passent en paramètres liés.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.tenancy import current_tenant_id

REPORT_FORMAT = "minefleet.retention-simulation/1"
MAX_RETENTION_DAYS = 36500

Action = Literal["DELETE", "ANONYMIZE", "REDACT"]

CATEGORY_LABELS: dict[str, str] = {
    "gps_raw": "Positions GPS brutes",
    "gps_quarantine": "Positions GPS en quarantaine (horodatage futur)",
    "gps_alert_positions": "Positions portées par les alertes GPS",
    "iot_measurements": "Mesures IoT (capteurs de roue)",
    "audit": "Journal d'audit",
    "accounts_drivers": "Comptes, sessions et conducteurs",
    "free_text": "Textes libres pouvant nommer une personne",
    "documents": "Documents et pièces justificatives",
}
CATEGORIES: tuple[str, ...] = tuple(CATEGORY_LABELS)

# Exceptions réutilisées (prédicats sur l'alias `x` de la table examinée).
_OPEN_ALERT_SAME_VEHICLE = (
    "EXISTS (SELECT 1 FROM gps_alert a WHERE a.tenant_id = x.tenant_id "
    "AND a.vehicle_id = x.vehicle_id AND a.closed_at IS NULL)"
)
_OPEN_INCIDENT_SAME_VEHICLE = (
    "EXISTS (SELECT 1 FROM hse_incident i WHERE i.tenant_id = x.tenant_id "
    "AND i.vehicle_id = x.vehicle_id AND i.status IN ('REPORTED', 'INVESTIGATING'))"
)


@dataclass(frozen=True)
class AnonymizedField:
    column: str
    replacement: str  # description de la valeur de remplacement (jamais exécutée ici)


@dataclass(frozen=True)
class TableRule:
    """Règle de simulation d'une table. Tous les fragments SQL sont des constantes de ce module."""

    category: str
    table: str
    action: Action
    date_expr: str
    date_basis: str
    site_expr: str | None
    personal_data: str
    current_mechanism: str
    obligation: str
    scope_filter: str | None = None
    exceptions: tuple[tuple[str, str], ...] = ()
    fk_guards: tuple[tuple[str, str], ...] = ()
    whole_table_reason: Literal["audit", "append_only"] | None = None
    purge_path: str | None = None
    anonymized_fields: tuple[AnonymizedField, ...] = ()


def _date_end_utc(column: str) -> str:
    """Colonne `date` : instant retenu = fin de la journée en UTC (indépendant du fuseau de session)."""
    return f"(({column} + 1)::timestamp AT TIME ZONE 'UTC')"


RULES: tuple[TableRule, ...] = (
    TableRule(
        category="gps_raw",
        table="fleet_gps_position",
        action="DELETE",
        date_expr="x.recorded_at",
        date_basis="recorded_at (horodatage du traceur, jamais corrigé)",
        site_expr="x.site_id",
        personal_data="latitude, longitude, vitesse et cap d'un engin conduit par un salarié identifiable "
        "par croisement avec les affectations ; device_id",
        current_mechanism="purge-gps : simulation par défaut ; purge réelle seulement avec --days et "
        "--approval (référence vérifiée en base), société par société, exceptions alerte/incident ouverts "
        "appliquées, audit gps.retention.purge (0117) ; aucune durée approuvée, aucune planification",
        obligation="preuve d'intégrité (horodatages non corrigés), reconstitution d'incident, alertes",
        exceptions=(
            ("open_gps_alert", _OPEN_ALERT_SAME_VEHICLE),
            ("open_hse_incident", _OPEN_INCIDENT_SAME_VEHICLE),
        ),
        purge_path="app.purge_gps_positions (propriétaire uniquement, toutes sociétés une à une, déclencheur "
        "levé le temps de la transaction, approbation exigée, audité)",
    ),
    TableRule(
        category="gps_quarantine",
        table="fleet_gps_quarantined_position",
        action="DELETE",
        date_expr="x.received_at",
        date_basis="received_at (horloge serveur ; recorded_at est futur par construction)",
        site_expr="x.site_id",
        personal_data="latitude, longitude, vitesse d'un engin ; discard_reason (texte libre)",
        current_mechanism="purge-gps --target quarantine : simulation par défaut ; purge réelle des seules "
        "positions DISCARDED avec --days et --approval, auditée (0117) ; aucune durée approuvée",
        obligation="trace du refus contractuel ; revue humaine des positions PENDING",
        exceptions=(("quarantine_pending_review", "x.status = 'PENDING'"),),
        purge_path="app.purge_gps_quarantined_positions (propriétaire uniquement, DISCARDED seulement, "
        "approbation exigée, audité)",
    ),
    TableRule(
        category="gps_alert_positions",
        table="gps_alert",
        action="ANONYMIZE",
        date_expr="COALESCE(x.closed_at, x.opened_at)",
        date_basis="closed_at, à défaut opened_at",
        site_expr="x.site_id",
        personal_data="latitude, longitude au déclenchement ; acknowledgement_note (texte libre)",
        current_mechanism="aucune purge ; positions conservées après purge-gps",
        obligation="historique de sécurité (excès de vitesse, zone interdite) ; notifications envoyées",
        exceptions=(
            ("open_gps_alert", "x.closed_at IS NULL"),
            ("open_hse_incident", _OPEN_INCIDENT_SAME_VEHICLE),
        ),
        anonymized_fields=(
            AnonymizedField("latitude", "position arrondie au centroïde du site (colonne NOT NULL)"),
            AnonymizedField("longitude", "position arrondie au centroïde du site (colonne NOT NULL)"),
            AnonymizedField("acknowledgement_note", "NULL"),
        ),
    ),
    TableRule(
        category="iot_measurements",
        table="iot_wheel_measurement",
        action="DELETE",
        date_expr="x.measured_at",
        date_basis="measured_at",
        site_expr="x.site_id",
        personal_data="aucune donnée nominative ; rattachable à un engin et donc à un conducteur",
        current_mechanism="aucune purge ; mf_app sans DELETE",
        obligation="preuve des décisions de revue IoT (iot_wheel_review_event, ajout seul)",
        fk_guards=(
            (
                "iot_wheel_review_event",
                "EXISTS (SELECT 1 FROM iot_wheel_review_event r WHERE r.tenant_id = x.tenant_id "
                "AND r.measurement_id = x.measurement_id)",
            ),
        ),
    ),
    TableRule(
        category="audit",
        table="audit_event",
        action="DELETE",
        date_expr="x.occurred_at",
        date_basis="occurred_at",
        site_expr="x.site_id",
        personal_data="ip_address, user_agent, acteur ; before_data/after_data (peuvent contenir des noms)",
        current_mechanism="aucune purge ; ajout seul (déclencheurs ligne ET instruction), chaîne de hachage",
        obligation="traçabilité des accès et décisions ; chaîne d'intégrité prev_hash/row_hash",
        whole_table_reason="audit",
    ),
    TableRule(
        category="accounts_drivers",
        table="user_account",
        action="ANONYMIZE",
        date_expr="x.updated_at",
        date_basis="updated_at (approximation : aucune date de désactivation dédiée)",
        site_expr=None,
        scope_filter="x.status = 'DISABLED' AND x.anonymized_at IS NULL",
        personal_data="email, display_name, phone ; secrets MFA et empreinte de mot de passe",
        current_mechanism="colonne anonymized_at présente mais jamais alimentée",
        obligation="références d'audit (actor_user_id) et des 66 tables liées à préserver",
        exceptions=(
            (
                "active_role_assignment",
                "EXISTS (SELECT 1 FROM user_role_assignment r WHERE r.tenant_id = x.tenant_id "
                "AND r.user_account_id = x.user_account_id AND r.revoked_at IS NULL "
                "AND (r.valid_to IS NULL OR r.valid_to > :as_of))",
            ),
            (
                "linked_active_driver",
                "EXISTS (SELECT 1 FROM driver d WHERE d.tenant_id = x.tenant_id "
                "AND d.user_account_id = x.user_account_id AND d.status <> 'INACTIVE')",
            ),
        ),
        anonymized_fields=(
            AnonymizedField("email", "anonymise-<user_account_id>@anonymise.invalid (unicité conservée)"),
            AnonymizedField("display_name", "« Compte anonymisé »"),
            AnonymizedField("phone", "NULL"),
            AnonymizedField("password_hash", "marqueur inutilisable (connexion impossible)"),
            AnonymizedField("mfa_secret_encrypted", "NULL"),
            AnonymizedField("mfa_pending_secret_encrypted", "NULL"),
        ),
    ),
    TableRule(
        category="accounts_drivers",
        table="auth_session",
        action="DELETE",
        date_expr="COALESCE(x.revoked_at, x.expires_at)",
        date_basis="revoked_at, à défaut expires_at",
        site_expr=None,
        personal_data="ip_address, user_agent",
        current_mechanism="aucune purge planifiée",
        obligation="enquête de sécurité sur les connexions ; partages GPS téléphone référencés",
        fk_guards=(
            (
                "fleet_gps_phone_share",
                "EXISTS (SELECT 1 FROM fleet_gps_phone_share p WHERE p.tenant_id = x.tenant_id "
                "AND p.auth_session_id = x.auth_session_id)",
            ),
        ),
    ),
    TableRule(
        category="accounts_drivers",
        table="driver",
        action="ANONYMIZE",
        date_expr=_date_end_utc("x.exit_date"),
        date_basis="exit_date (fin de journée UTC)",
        site_expr="x.site_id",
        scope_filter="x.status = 'INACTIVE' AND x.anonymized_at IS NULL",
        personal_data="employee_number, last_name, first_name, phone, external_company_name",
        current_mechanism="colonne anonymized_at présente mais jamais alimentée",
        obligation="missions, affectations, carburant et habilitations référencent le conducteur",
        exceptions=(
            (
                "open_mission",
                "EXISTS (SELECT 1 FROM mission m WHERE m.tenant_id = x.tenant_id "
                "AND m.driver_id = x.driver_id AND m.status NOT IN ('COMPLETED', 'CANCELLED'))",
            ),
            (
                "open_vehicle_assignment",
                "EXISTS (SELECT 1 FROM vehicle_assignment v WHERE v.tenant_id = x.tenant_id "
                "AND v.driver_id = x.driver_id AND v.status IN ('PLANNED', 'ACTIVE', 'SUSPENDED'))",
            ),
        ),
        anonymized_fields=(
            AnonymizedField("employee_number", "ANON-<8 premiers caractères de driver_id> (NOT NULL)"),
            AnonymizedField("last_name", "« ANONYMISÉ » (NOT NULL)"),
            AnonymizedField("first_name", "« ANONYMISÉ » (NOT NULL)"),
            AnonymizedField("phone", "NULL"),
            AnonymizedField("external_company_name", "NULL"),
        ),
    ),
    TableRule(
        category="free_text",
        table="hse_incident",
        action="REDACT",
        date_expr="COALESCE(x.closed_at, x.occurred_at)",
        date_basis="closed_at, à défaut occurred_at",
        site_expr="x.site_id",
        personal_data="title, description, location_note, immediate_actions, root_cause, "
        "investigation_summary (peuvent nommer des victimes ou témoins)",
        current_mechanism="aucune purge ni rédaction",
        obligation="déclarations HSE et enquêtes ; hse_incident_event (ajout seul) référence l'incident",
        exceptions=(("open_hse_incident", "x.status IN ('REPORTED', 'INVESTIGATING')"),),
        anonymized_fields=(
            AnonymizedField("title", "« [texte retiré] » (NOT NULL)"),
            AnonymizedField("description", "« [texte retiré] » (NOT NULL)"),
            AnonymizedField("location_note", "NULL"),
            AnonymizedField("immediate_actions", "NULL"),
            AnonymizedField("root_cause", "« [texte retiré] » si CLOSED (contrainte ck_hsei_closed)"),
            AnonymizedField("investigation_summary", "NULL"),
        ),
    ),
    TableRule(
        category="free_text",
        table="mission",
        action="REDACT",
        date_expr="x.created_at",
        date_basis="created_at",
        site_expr="x.site_id",
        scope_filter="(x.notes IS NOT NULL OR x.status_reason IS NOT NULL)",
        personal_data="notes, status_reason",
        current_mechanism="aucune purge ni rédaction",
        obligation="traçabilité des rotations et litiges de transport",
        exceptions=(("open_mission", "x.status NOT IN ('COMPLETED', 'CANCELLED')"),),
        anonymized_fields=(
            AnonymizedField("notes", "NULL"),
            AnonymizedField("status_reason", "NULL"),
        ),
    ),
    TableRule(
        category="free_text",
        table="work_order",
        action="REDACT",
        date_expr="COALESCE(x.closed_at, x.created_at)",
        date_basis="closed_at, à défaut created_at",
        site_expr="x.site_id",
        personal_data="description, diagnosis, work_done, parts_note, status_reason",
        current_mechanism="aucune purge ni rédaction",
        obligation="historique d'entretien de l'engin (sécurité, garantie)",
        exceptions=(("open_work_order", "x.status NOT IN ('CLOSED', 'REJECTED', 'CANCELLED')"),),
        anonymized_fields=(
            AnonymizedField("description", "NULL"),
            AnonymizedField("diagnosis", "NULL"),
            AnonymizedField("work_done", "NULL"),
            AnonymizedField("parts_note", "NULL"),
            AnonymizedField("status_reason", "NULL"),
        ),
    ),
    TableRule(
        category="documents",
        table="legal_contract_document",
        action="DELETE",
        date_expr="x.created_at",
        date_basis="created_at (dépôt)",
        site_expr="(SELECT c.site_id FROM legal_contract c WHERE c.tenant_id = x.tenant_id "
        "AND c.contract_id = x.contract_id)",
        personal_data="original_filename ; contenu du fichier en stockage objet (non lu ici)",
        current_mechanism="aucune purge ; le fichier objet n'est pas couvert par la base",
        obligation="preuve contractuelle : le document courant (sha256 du contrat) fait foi",
        exceptions=(
            (
                "current_contract_document",
                "EXISTS (SELECT 1 FROM legal_contract c WHERE c.tenant_id = x.tenant_id "
                "AND c.contract_id = x.contract_id AND c.document_sha256 = x.sha256)",
            ),
        ),
    ),
    TableRule(
        category="documents",
        table="vehicle_document",
        action="DELETE",
        date_expr=_date_end_utc("x.valid_until"),
        date_basis="valid_until (fin de journée UTC)",
        site_expr="(SELECT v.site_id FROM vehicle v WHERE v.tenant_id = x.tenant_id "
        "AND v.vehicle_id = x.vehicle_id)",
        scope_filter="x.valid_until IS NOT NULL",
        personal_data="reference, issuer ; status_reason (texte libre)",
        current_mechanism="aucune purge",
        obligation="conformité réglementaire de l'engin (assurance, visite technique)",
    ),
    TableRule(
        category="documents",
        table="driver_license",
        action="DELETE",
        date_expr=_date_end_utc("x.expiry_date"),
        date_basis="expiry_date (fin de journée UTC)",
        site_expr="(SELECT d.site_id FROM driver d WHERE d.tenant_id = x.tenant_id "
        "AND d.driver_id = x.driver_id)",
        scope_filter="x.expiry_date IS NOT NULL",
        personal_data="license_number, document_reference ; status_note (texte libre)",
        current_mechanism="aucune purge",
        obligation="preuve d'habilitation à la date d'une mission ou d'un incident",
        exceptions=(
            (
                "active_driver",
                "EXISTS (SELECT 1 FROM driver d WHERE d.tenant_id = x.tenant_id "
                "AND d.driver_id = x.driver_id AND d.status <> 'INACTIVE')",
            ),
        ),
    ),
)


class PolicyError(ValueError):
    """Politique de simulation invalide (message en français, sans donnée)."""


@dataclass(frozen=True)
class Policy:
    retention_days: Mapping[str, int] = field(default_factory=dict)


def parse_policy(raw: object) -> Policy:
    """Valide une politique `{"version": 1, "categories": {"<catégorie>": {"retention_days": N}}}`.

    Refuse : clé inconnue, catégorie inconnue, durée non entière, négative, nulle ou démesurée.
    `retention_days: null` ou catégorie absente = NON CONFIGURÉE (jamais « rien à purger »).
    """
    if not isinstance(raw, dict):
        raise PolicyError("la politique doit être un objet JSON")
    unknown = set(raw) - {"version", "categories", "note"}
    if unknown:
        raise PolicyError(f"clés inconnues : {', '.join(sorted(unknown))}")
    if raw.get("version") != 1:
        raise PolicyError("version de politique attendue : 1")
    categories = raw.get("categories", {})
    if not isinstance(categories, dict):
        raise PolicyError("« categories » doit être un objet")
    days: dict[str, int] = {}
    for name, entry in categories.items():
        if name not in CATEGORY_LABELS:
            raise PolicyError(f"catégorie inconnue : {name!r} (attendu : {', '.join(CATEGORIES)})")
        if not isinstance(entry, dict) or set(entry) - {"retention_days"}:
            raise PolicyError(f"{name} : seul « retention_days » est accepté")
        value = entry.get("retention_days")
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int):
            raise PolicyError(f"{name} : retention_days doit être un entier de jours")
        if value < 1:
            raise PolicyError(f"{name} : retention_days doit être d'au moins 1 jour (reçu {value})")
        if value > MAX_RETENTION_DAYS:
            raise PolicyError(f"{name} : retention_days au plus {MAX_RETENTION_DAYS}")
        days[name] = value
    return Policy(retention_days=days)


def parse_as_of(value: str) -> datetime:
    """Date de référence ISO 8601 AVEC fuseau, ramenée en UTC (un instant sans fuseau est ambigu)."""
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise PolicyError("as-of : date ISO 8601 invalide") from exc
    if parsed.tzinfo is None:
        raise PolicyError("as-of : fuseau obligatoire (ex. 2026-12-15T00:00:00+00:00)")
    return parsed.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def _require_read_only(session: Session, tenant_id: uuid.UUID) -> None:
    if session.execute(text("SHOW transaction_read_only")).scalar_one() != "on":
        raise RuntimeError("simulation refusée : la transaction doit être en lecture seule")
    if current_tenant_id(session) != tenant_id:
        raise RuntimeError("simulation refusée : contexte tenant absent ou différent")


def _blockers(session: Session, rule: TableRule) -> dict[str, Any]:
    row = session.execute(
        text(
            "SELECT c.relrowsecurity, c.relforcerowsecurity, "
            "has_table_privilege(c.oid, 'DELETE'), has_table_privilege(c.oid, 'UPDATE'), "
            "COALESCE((SELECT array_agg(t.tgname::text ORDER BY t.tgname) FROM pg_trigger t "
            "JOIN pg_proc p ON p.oid = t.tgfoid WHERE t.tgrelid = c.oid AND NOT t.tgisinternal "
            "AND p.proname LIKE '%append_only%'), '{}') "
            "FROM pg_class c WHERE c.oid = to_regclass(:t)"
        ),
        {"t": rule.table},
    ).one()
    # Une clé étrangère ON DELETE CASCADE ne bloque pas la suppression : la ligne dérivée part avec la
    # ligne source (ex. gps_position_normalized, P9-06). Elle est listée à part, jamais ignorée.
    references = session.execute(
        text(
            "SELECT DISTINCT conrelid::regclass::text AS source_table,"
            " confdeltype = 'c' AS on_delete_cascade FROM pg_constraint "
            "WHERE contype = 'f' AND confrelid = to_regclass(:t) AND conparentid = 0 ORDER BY 1"
        ),
        {"t": rule.table},
    ).all()
    referencing = [r.source_table for r in references if not r.on_delete_cascade]
    cascaded = [r.source_table for r in references if r.on_delete_cascade]
    not_null = []
    if rule.anonymized_fields:
        not_null = list(
            session.execute(
                text(
                    "SELECT attname::text FROM pg_attribute WHERE attrelid = to_regclass(:t) "
                    "AND attname = ANY(:cols) AND attnotnull ORDER BY 1"
                ),
                {"t": rule.table, "cols": [f.column for f in rule.anonymized_fields]},
            ).scalars()
        )
    return {
        "rls_enabled": bool(row[0]),
        "rls_forced": bool(row[1]),
        "app_role_can_delete": bool(row[2]),
        "app_role_can_update": bool(row[3]),
        "append_only_triggers": list(row[4]),
        "referenced_by": referencing,
        "deleted_in_cascade": cascaded,
        "not_null_fields_to_replace": not_null,
        "purge_path": rule.purge_path,
    }


def _inventory(session: Session, rule: TableRule) -> dict[str, Any]:
    scope = f"WHERE {rule.scope_filter}" if rule.scope_filter else ""
    count_all = f"SELECT count(*) FROM {rule.table}"  # noqa: S608 (constantes du module)
    total = session.execute(text(count_all)).scalar_one()
    bounds = f"SELECT count(*), min({rule.date_expr}), max({rule.date_expr}) FROM {rule.table} x {scope}"  # noqa: S608
    in_scope, oldest, newest = session.execute(text(bounds)).one()
    return {
        "total_rows": int(total),
        "in_scope_rows": int(in_scope),
        "oldest": _iso(oldest),
        "newest": _iso(newest),
    }


def _protections(rule: TableRule) -> list[tuple[str, str]]:
    """(motif, prédicat SQL) ; un motif de table entière s'applique à toutes les lignes candidates."""
    reasons: list[tuple[str, str]] = []
    if rule.whole_table_reason is not None:
        reasons.append((rule.whole_table_reason, "true"))
    if rule.action == "DELETE":
        reasons.extend((f"foreign_key:{table}", predicate) for table, predicate in rule.fk_guards)
    reasons.extend((f"exception:{code}", predicate) for code, predicate in rule.exceptions)
    return reasons


def _candidates(session: Session, rule: TableRule, cutoff: datetime, as_of: datetime) -> dict[str, Any]:
    reasons = _protections(rule)
    flags = [f"({predicate}) AS r{i}" for i, (_, predicate) in enumerate(reasons)]
    fields = [f"(x.{f.column} IS NOT NULL) AS f{i}" for i, f in enumerate(rule.anonymized_fields)]
    protected = " OR ".join(f"r{i}" for i in range(len(reasons))) or "false"
    scope = f" AND {rule.scope_filter}" if rule.scope_filter else ""
    site = rule.site_expr or "NULL::uuid"
    columns = "".join(f", {column}" for column in flags + fields)
    source = f"FROM {rule.table} x WHERE {rule.date_expr} < :cutoff{scope}"
    cte = (
        f"WITH c AS (SELECT {rule.date_expr} AS d, {site} AS s, pg_column_size(x.*) AS b{columns} {source}), "
    )
    cte += f"p AS (SELECT c.*, ({protected}) AS prot FROM c) "  # noqa: S608
    params = {"cutoff": cutoff, "as_of": as_of}
    aggregates = [
        "count(*)",
        "min(d)",
        "max(d)",
        "COALESCE(sum(b), 0)",
        "count(*) FILTER (WHERE prot)",
        "COALESCE(sum(b) FILTER (WHERE NOT prot), 0)",
        *(f"count(*) FILTER (WHERE r{i})" for i in range(len(reasons))),
        *(f"count(*) FILTER (WHERE f{i} AND NOT prot)" for i in range(len(rule.anonymized_fields))),
    ]
    totals = cte + "SELECT " + ", ".join(aggregates) + " FROM p"  # noqa: S608 (constantes du module)
    row = session.execute(text(totals), params).one()
    rows, oldest, newest, size, n_protected, eligible_size = row[:6]
    by_reason = {name: int(row[6 + i]) for i, (name, _) in enumerate(reasons)}
    field_counts = [int(v) for v in row[6 + len(reasons) :]]
    per_site = cte + "SELECT p.s, st.code, count(*), count(*) FILTER (WHERE prot) FROM p "  # noqa: S608
    per_site += "LEFT JOIN site st ON st.site_id = p.s GROUP BY p.s, st.code"
    sites = session.execute(text(per_site), params).all()
    by_site = sorted(
        (
            {
                "site_id": None if s is None else str(s),
                "site_code": code,
                "rows": int(n),
                "protected_rows": int(np),
            }
            for s, code, n, np in sites
        ),
        key=lambda item: (item["site_code"] is None, item["site_code"] or "", item["site_id"] or ""),
    )
    result: dict[str, Any] = {
        "rows": int(rows),
        "oldest": _iso(oldest),
        "newest": _iso(newest),
        "estimated_bytes": int(size),
        "protected_rows": int(n_protected),
        "protected_by_reason": by_reason,
        "eligible_rows": int(rows) - int(n_protected),
        "eligible_estimated_bytes": int(eligible_size),
        "by_site": by_site,
    }
    if rule.anonymized_fields:
        result["anonymization_preview"] = {
            "executed": False,
            "fields": [
                {"column": f.column, "would_replace_values": count, "replacement": f.replacement}
                for f, count in zip(rule.anonymized_fields, field_counts, strict=True)
            ],
        }
    return result


def simulate(session: Session, tenant_id: uuid.UUID, policy: Policy, as_of: datetime) -> dict[str, Any]:
    """Rapport de simulation d'UNE société. L'appelant ouvre la transaction en lecture seule, pose le
    contexte tenant (RLS) puis annule la transaction ; ces deux préconditions sont revérifiées ici."""
    if as_of.tzinfo is None:
        raise PolicyError("as_of doit porter un fuseau")
    as_of = as_of.astimezone(UTC)
    _require_read_only(session, tenant_id)
    categories = []
    for category in CATEGORIES:
        days = policy.retention_days.get(category)
        cutoff = None if days is None else as_of - timedelta(days=days)
        tables = []
        for rule in (r for r in RULES if r.category == category):
            tables.append(
                {
                    "table": rule.table,
                    "action": rule.action,
                    "date_basis": rule.date_basis,
                    "personal_data": rule.personal_data,
                    "current_mechanism": rule.current_mechanism,
                    "obligation": rule.obligation,
                    "technical_blockers": _blockers(session, rule),
                    "inventory": _inventory(session, rule),
                    "candidates": None if cutoff is None else _candidates(session, rule, cutoff, as_of),
                }
            )
        categories.append(
            {
                "category": category,
                "label": CATEGORY_LABELS[category],
                "status": "NOT_CONFIGURED" if days is None else "CONFIGURED",
                "status_label": "non configurée" if days is None else "durée de simulation fournie",
                "retention_days": days,
                "cutoff": _iso(cutoff),
                "tables": tables,
            }
        )
    write_xid = session.execute(text("SELECT pg_current_xact_id_if_assigned()")).scalar_one()
    return {
        "format": REPORT_FORMAT,
        "mode": "SIMULATION",
        "approved_policy": False,
        "notice": "Simulation uniquement : aucune durée n'est approuvée ; validation juridique (droit "
        "guinéen, avocat local) et métier requise avant toute purge réelle. Ce rapport n'est pas un "
        "avis juridique.",
        "tenant_id": str(tenant_id),
        "as_of": _iso(as_of),
        "read_only_transaction": True,
        "write_transaction_id_assigned": write_xid is not None,
        "legal_hold": {
            "status": "NOT_MODELED",
            "label": "non modélisée dans le schéma ; à vérifier hors application avant toute purge",
        },
        "categories": categories,
    }


def summary(report: Mapping[str, Any]) -> str:
    """Résumé lisible (français), sans aucune valeur personnelle : seulement des comptes et des dates."""
    lines = [
        f"SIMULATION de conservation — société {report['tenant_id']} — référence {report['as_of']}",
        "Aucune suppression ni anonymisation exécutée. Aucune durée approuvée "
        "(validation juridique requise).",
        f"Suspension légale : {report['legal_hold']['label']}.",
    ]
    for category in report["categories"]:
        head = f"- {category['label']} [{category['category']}] : "
        if category["status"] == "NOT_CONFIGURED":
            lines.append(head + "NON CONFIGURÉE (aucune conclusion : ce n'est pas « rien à purger »)")
            continue
        lines.append(head + f"{category['retention_days']} j, avant le {category['cutoff']}")
        for table in category["tables"]:
            c = table["candidates"]
            reasons = ", ".join(f"{k}={v}" for k, v in sorted(c["protected_by_reason"].items()) if v)
            lines.append(
                f"    {table['table']} ({table['action']}) : {c['rows']} concernées, "
                f"{c['protected_rows']} protégées{f' ({reasons})' if reasons else ''}, "
                f"{c['eligible_rows']} éligibles ≈ {c['eligible_estimated_bytes']} octets ; "
                f"période {c['oldest'] or '-'} → {c['newest'] or '-'}"
            )
    return "\n".join(lines)
