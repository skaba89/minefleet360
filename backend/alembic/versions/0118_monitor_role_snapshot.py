"""Supervision à privilèges minimaux (FINAL99 P11-23) : relevé d'observabilité sans super-utilisateur.

Le collecteur P9-28 (infra/deploy/collect-observability.py) lisait la base en super-utilisateur, seule façon de
voir toutes les sociétés sous la RLS forcée. Cette migration fournit à la place UNE fonction étroite :

- schéma `monitor` (propriétaire mf_owner, aucun droit PUBLIC) ;
- `monitor.snapshot()` : SECURITY DEFINER, `search_path` fixé, lecture seule, renvoie le relevé JSON de
  schéma 1 (agrégats uniquement : code de société, horodatages UTC des dernières données, statut des derniers
  passages de normalisation, couverture des partitions d'audit ; jamais une ligne, une position, un engin,
  une personne ni un message d'erreur). EXECUTE révoqué à PUBLIC (donc à mf_app) et accordé au seul rôle
  `mf_monitor` s'il existe déjà ; sinon, accordé à l'activation (infra/db/monitor-role.sql).

Le rôle `mf_monitor` (connexion, ni super-utilisateur ni BYPASSRLS, aucun droit sur les tables) est un objet
de l'instance, hors Alembic : créé NOLOGIN par infra/db/init/00_bootstrap.sh, rendu connectable par le
propriétaire seulement (docs/ops/OBSERVABILITE_SONDES.md §4). La migration ne le crée pas (mf_owner n'a pas
CREATEROLE) et n'échoue pas s'il est absent : la recette peut monter de version sans lui.

La fonction appartient à mf_owner, soumis à la RLS forcée. Pour qu'elle voie toutes les sociétés sans
BYPASSRLS ni désactivation de la RLS (verrou ACCESS EXCLUSIVE, interdit en lecture seule), quatre politiques
SELECT sont ajoutées POUR mf_owner SEULEMENT :

- `tenant.monitor_owner_tenant_list` : liste des sociétés, seulement sous le marqueur de transaction
  `app.monitor_snapshot = 'on'`, posé par la fonction le temps de cette lecture puis retiré ;
- `monitor_owner_read` sur fleet_gps_position, ingestion_journal, normalization_watermark :
  `tenant_id = app.current_tenant_id()` (une société à la fois).

La fonction pose elle-même le contexte (marqueur pour la liste, puis chaque société) et rétablit celui de
l'appelant en sortie. mf_owner étant propriétaire
de ces tables (il peut déjà en lever la RLS), ces politiques ne lui donnent aucun pouvoir nouveau ; mf_app
n'en reçoit aucune.

Revision ID: 0118
Revises: 0117
"""

from app.core.migration_tools import run_sql

revision = "0118"
down_revision = "0117"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE SCHEMA monitor AUTHORIZATION mf_owner;
REVOKE ALL ON SCHEMA monitor FROM PUBLIC;

-- Liste des sociétés : seulement pendant monitor.snapshot(), qui pose le marqueur app.monitor_snapshot le temps
-- de la lecture. Le contexte plateforme seul ne suffit pas : d'autres lectures du propriétaire en contexte
-- plateforme (iot-entitlement, 0082) ne doivent pas voir plus qu'avant.
CREATE POLICY monitor_owner_tenant_list ON tenant FOR SELECT TO mf_owner
  USING (current_setting('app.monitor_snapshot', true) = 'on');
CREATE POLICY monitor_owner_read ON fleet_gps_position FOR SELECT TO mf_owner
  USING (tenant_id = app.current_tenant_id());
CREATE POLICY monitor_owner_read ON ingestion_journal FOR SELECT TO mf_owner
  USING (tenant_id = app.current_tenant_id());
CREATE POLICY monitor_owner_read ON normalization_watermark FOR SELECT TO mf_owner
  USING (tenant_id = app.current_tenant_id());

-- Relevé d'observabilité, schéma 1 (même contenu que la requête P9-28 qu'il remplace). Les objets facultatifs
-- sont détectés : une instruction n'est préparée que si sa table existe.
CREATE FUNCTION monitor.snapshot() RETURNS text
  LANGUAGE plpgsql VOLATILE SECURITY DEFINER
  SET search_path = pg_catalog, pg_temp
  SET "TimeZone" = 'UTC'
AS $fn$
DECLARE
  caller_context text := coalesce(current_setting('app.tenant_id', true), '');
  caller_marker text := coalesce(current_setting('app.monitor_snapshot', true), '');
  fmt constant text := 'YYYY-MM-DD"T"HH24:MI:SS"Z"';
  scan constant integer := 36;  -- mois examinés après le mois courant (MAX_MONTHS_AHEAD)
  has_journal boolean := to_regclass('public.ingestion_journal') IS NOT NULL;
  has_watermark boolean := to_regclass('public.normalization_watermark') IS NOT NULL;
  has_audit boolean := EXISTS (
    SELECT 1 FROM pg_partitioned_table WHERE partrelid = to_regclass('public.audit_event'));
  ids uuid[];
  codes text[];
  demos boolean[];
  statuses text[];
  entries json[] := '{}';
  gps text;
  journal text;
  normalization json;
  audit json;
BEGIN
  -- Liste des sociétés (hors société technique de la plateforme), lue sous le marqueur puis figée.
  PERFORM set_config('app.monitor_snapshot', 'on', true);
  SELECT array_agg(t.tenant_id ORDER BY t.code), array_agg(t.code::text ORDER BY t.code),
         array_agg(t.is_demo ORDER BY t.code), array_agg(t.status::text ORDER BY t.code)
    INTO ids, codes, demos, statuses
    FROM public.tenant t WHERE t.tenant_id <> app.platform_tenant_id();
  PERFORM set_config('app.monitor_snapshot', caller_marker, true);

  FOR i IN 1 .. coalesce(array_length(ids, 1), 0) LOOP
    PERFORM set_config('app.tenant_id', ids[i]::text, true);
    -- Dernière position reçue (horloge serveur) : index ix_fgp_received.
    SELECT to_char(max(p.received_at) AT TIME ZONE 'UTC', fmt) INTO gps
      FROM public.fleet_gps_position p WHERE p.tenant_id = ids[i];
    journal := NULL;
    IF has_journal THEN
      SELECT to_char(max(j.received_at) AT TIME ZONE 'UTC', fmt) INTO journal
        FROM public.ingestion_journal j WHERE j.tenant_id = ids[i];
    END IF;
    normalization := NULL;
    IF has_watermark THEN
      -- Flux, statut et fin du dernier passage ; jamais le code ni le message d'erreur.
      SELECT coalesce(json_agg(json_build_object(
               'flow', w.flow, 'status', w.last_run_status,
               'finished_at', to_char(w.last_run_finished_at AT TIME ZONE 'UTC', fmt)) ORDER BY w.flow), '[]'::json)
        INTO normalization
        FROM public.normalization_watermark w WHERE w.tenant_id = ids[i];
    END IF;
    entries := entries || json_build_object(
      'code', codes[i], 'demo', demos[i], 'status', statuses[i],
      'gps_last_received_at', gps, 'journal_last_received_at', journal, 'normalization', normalization);
  END LOOP;

  -- Couverture des partitions d'audit : mêmes noms et bornes que app.ensure_audit_partitions (0004) et
  -- app/audit/partitions.py ; catalogue seulement.
  audit := NULL;
  IF has_audit THEN
    WITH months AS (
      SELECT i, (date_trunc('month', now() AT TIME ZONE 'UTC') + make_interval(months => i))::date AS m
      FROM generate_series(0, scan) AS i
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
      'covered_months', coalesce((SELECT min(i) FROM checked WHERE NOT ok), scan + 1) - 1,
      'scan_months', scan,
      'default_bytes', (
        SELECT pg_relation_size(c.oid) FROM pg_inherits h JOIN pg_class c ON c.oid = h.inhrelid
        WHERE h.inhparent = 'public.audit_event'::regclass AND c.relname = 'audit_event_default'
          AND pg_get_expr(c.relpartbound, c.oid) = 'DEFAULT'))
      INTO audit;
  END IF;

  -- Contexte de l'appelant rétabli (en cas d'erreur, l'annulation de la transaction le rétablit).
  PERFORM set_config('app.tenant_id', caller_context, true);
  RETURN json_build_object(
    'schema', 1,
    'generated_at', to_char(clock_timestamp() AT TIME ZONE 'UTC', fmt),
    'database', json_build_object(
      'in_recovery', pg_is_in_recovery(),
      'server_version_num', current_setting('server_version_num')::int),
    'features', json_build_object(
      'ingestion_journal', has_journal, 'normalization_watermark', has_watermark,
      'audit_partitioned', has_audit),
    'tenants', array_to_json(entries),
    'audit_partitions', audit)::text;
END
$fn$;
REVOKE ALL ON FUNCTION monitor.snapshot() FROM PUBLIC;
COMMENT ON FUNCTION monitor.snapshot() IS
  'P11-23 : relevé d''observabilité agrégé (schéma 1), lecture seule ; EXECUTE réservé à mf_monitor.';

-- Droits du rôle de supervision s'il existe déjà (créé hors Alembic, NOLOGIN tant que non activé).
DO $grant$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mf_monitor') THEN
    GRANT USAGE ON SCHEMA monitor TO mf_monitor;
    GRANT EXECUTE ON FUNCTION monitor.snapshot() TO mf_monitor;
  END IF;
END
$grant$;
"""

DOWNGRADE = r"""
DROP FUNCTION monitor.snapshot();
DROP SCHEMA monitor;
DROP POLICY monitor_owner_read ON normalization_watermark;
DROP POLICY monitor_owner_read ON ingestion_journal;
DROP POLICY monitor_owner_read ON fleet_gps_position;
DROP POLICY monitor_owner_tenant_list ON tenant;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    # Aucune donnée détruite (fonction, schéma vide, politiques) : downgrade permis hors local/test/ci.
    run_sql(DOWNGRADE)
