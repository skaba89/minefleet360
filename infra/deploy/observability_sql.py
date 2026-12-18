"""Requêtes en LECTURE SEULE du relevé d'observabilité (P9-28), partagées par le collecteur et ses tests.

Deux requêtes, chacune un seul SELECT renvoyant un objet JSON en texte :

1. ``FEATURES_QUERY`` détecte ce que la base déployée possède réellement (la recette peut avoir un retard de
   migration : journal d'ingestion 0113, curseurs de normalisation 0115, audit partitionné 0004) ;
2. ``snapshot_query(features)`` n'interroge que ces objets-là, pour ne jamais échouer sur une table absente.

Le relevé ne contient que des agrégats : code de société, horodatages UTC des derniers événements, statut des
derniers passages de normalisation, couverture des partitions d'audit. Jamais une position, un identifiant
d'engin ou de personne, ni un message d'erreur. Bibliothèque standard uniquement (exécuté hors image API).

Le rôle qui exécute la requête détermine ce qu'elle voit : sous la RLS forcée, le rôle applicatif ne voit que
la société de son contexte (vérifié par backend/tests/test_ops_observability_sql.py) ; le collecteur l'exécute
en super-utilisateur, dans une transaction READ ONLY bornée (collect-observability.py), comme
database-fingerprint.sql.
"""

from __future__ import annotations

SCHEMA_VERSION = 1
FEATURE_KEYS = ("ingestion_journal", "normalization_watermark", "audit_partitioned")

# Société technique de la plateforme (app.core.tenancy.PLATFORM_TENANT_ID) : jamais surveillée.
PLATFORM_TENANT_ID = "00000000-0000-4000-8000-000000000001"
# Horizon d'examen des partitions d'audit (mois après le mois courant), aligné sur MAX_MONTHS_AHEAD (36).
AUDIT_SCAN_MONTHS = 36

_UTC = '\'YYYY-MM-DD"T"HH24:MI:SS"Z"\''

FEATURES_QUERY = """
SELECT json_build_object(
  'ingestion_journal', to_regclass('public.ingestion_journal') IS NOT NULL,
  'normalization_watermark', to_regclass('public.normalization_watermark') IS NOT NULL,
  'audit_partitioned', EXISTS (
    SELECT 1 FROM pg_partitioned_table WHERE partrelid = to_regclass('public.audit_event'))
)::text
""".strip()


def _utc(expression: str) -> str:
    return f"to_char(({expression}) AT TIME ZONE 'UTC', {_UTC})"


# Dernière position reçue (horloge serveur) : index ix_fgp_received (0115) ; avant 0115, borné par
# statement_timeout du collecteur.
_GPS = "(SELECT " + _utc("max(p.received_at)") + " FROM fleet_gps_position p WHERE p.tenant_id = t.tenant_id)"
# Dernière entrée du journal d'ingestion (P9-05), tout statut : index ix_ingestion_journal_received.
_JOURNAL = (
    "(SELECT " + _utc("max(j.received_at)") + " FROM ingestion_journal j WHERE j.tenant_id = t.tenant_id)"
)
# Curseurs de normalisation (P9-06) : flux, statut et fin du dernier passage ; jamais le code d'erreur.
_NORMALIZATION = (
    "(SELECT coalesce(json_agg(json_build_object('flow', w.flow, 'status', w.last_run_status, 'finished_at', "
    + _utc("w.last_run_finished_at")
    + ") ORDER BY w.flow), '[]'::json) FROM normalization_watermark w WHERE w.tenant_id = t.tenant_id)"
)

# Même nom et mêmes bornes que app.ensure_audit_partitions (0004) et app/audit/partitions.py : mois
# consécutifs couverts APRÈS le mois courant (-1 : mois courant absent) et taille de la partition par défaut
# (NULL : partition par défaut absente). Exige TimeZone = UTC dans la session (bornes rendues en texte).
_AUDIT = f"""(
  WITH months AS (
    SELECT i, (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => i))::date AS m
    FROM generate_series(0, {AUDIT_SCAN_MONTHS}) AS i
  ), expected AS (
    SELECT i, format('audit_event_y%sm%s', to_char(m, 'YYYY'), to_char(m, 'MM')) AS name,
           format('FOR VALUES FROM (%L) TO (%L)', (m::timestamp AT TIME ZONE 'UTC'),
                  ((m + interval '1 month')::timestamp AT TIME ZONE 'UTC')) AS bound
    FROM months
  ), checked AS (
    SELECT e.i, EXISTS (
      SELECT 1 FROM pg_inherits h JOIN pg_class c ON c.oid = h.inhrelid
      WHERE h.inhparent = 'public.audit_event'::regclass AND c.relnamespace = 'public'::regnamespace
        AND c.relname = e.name AND pg_get_expr(c.relpartbound, c.oid) = e.bound) AS ok
    FROM expected e
  )
  SELECT json_build_object(
    'covered_months', coalesce((SELECT min(i) FROM checked WHERE NOT ok), {AUDIT_SCAN_MONTHS + 1}) - 1,
    'scan_months', {AUDIT_SCAN_MONTHS},
    'default_bytes', (
      SELECT pg_relation_size(c.oid) FROM pg_inherits h JOIN pg_class c ON c.oid = h.inhrelid
      WHERE h.inhparent = 'public.audit_event'::regclass AND c.relname = 'audit_event_default'
        AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT'))
)"""


def parse_features(raw: object) -> dict[str, bool]:
    """Valide la réponse de FEATURES_QUERY (objet JSON de booléens, clés connues uniquement)."""
    if not isinstance(raw, dict) or set(raw) != set(FEATURE_KEYS):
        raise ValueError("réponse de détection inattendue")
    if not all(isinstance(raw[key], bool) for key in FEATURE_KEYS):
        raise ValueError("réponse de détection inattendue")
    return {key: bool(raw[key]) for key in FEATURE_KEYS}


def snapshot_query(features: dict[str, bool]) -> str:
    """SELECT unique du relevé, limité aux objets présents (aucune table absente n'est nommée)."""
    features = parse_features(features)
    journal = _JOURNAL if features["ingestion_journal"] else "NULL::text"
    normalization = _NORMALIZATION if features["normalization_watermark"] else "NULL::json"
    audit = _AUDIT if features["audit_partitioned"] else "NULL::json"
    flags = ", ".join(f"'{key}', {'true' if features[key] else 'false'}" for key in FEATURE_KEYS)
    return f"""
SELECT json_build_object(
  'schema', {SCHEMA_VERSION},
  'generated_at', {_utc("clock_timestamp()")},
  'database', json_build_object(
    'in_recovery', pg_is_in_recovery(),
    'server_version_num', current_setting('server_version_num')::int),
  'features', json_build_object({flags}),
  'tenants', coalesce((
    SELECT json_agg(json_build_object(
      'code', t.code,
      'demo', t.is_demo,
      'status', t.status,
      'gps_last_received_at', {_GPS},
      'journal_last_received_at', {journal},
      'normalization', {normalization}
    ) ORDER BY t.code)
    FROM tenant t WHERE t.tenant_id <> '{PLATFORM_TENANT_ID}'::uuid), '[]'::json),
  'audit_partitions', {audit}
)::text
""".strip()


def read_only_script(query: str) -> str:
    """Script psql : transaction READ ONLY bornée, annulée en fin de lecture, une seule ligne en sortie."""
    return "\n".join(
        (
            "\\set ON_ERROR_STOP 1",
            "BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;",
            "SET LOCAL statement_timeout = '20s';",
            "SET LOCAL lock_timeout = '2s';",
            "SET LOCAL idle_in_transaction_session_timeout = '30s';",
            "SET LOCAL TimeZone = 'UTC';",
            f"{query};",
            "ROLLBACK;",
            "",
        )
    )
