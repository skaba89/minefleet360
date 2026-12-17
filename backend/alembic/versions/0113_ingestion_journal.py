"""Journal d'ingestion machine en ajout seul (FINAL99 P9-05) et ajout seul de `iot_wheel_measurement`.

Une ligne par message reçu **après authentification** d'un traceur GPS (`POST /gps/telemetry`) ou d'une
passerelle TPMS (`POST /iot/telemetry/tpms`) : provenance (flux, canal, liaison ou passerelle, appareil), contrat
de données versionné, horodatages source et réception, issue (ACCEPTED, DUPLICATE, REJECTED, QUARANTINED), motif
normalisé, clé de déduplication, empreinte SHA-256 et lien vers la ligne produite. Aucune coordonnée, aucun corps,
aucun secret n'est stocké. Les identifiants de la ligne produite ne sont pas des clés étrangères : le journal
survit à une purge des positions, et l'écart devient visible dans la réconciliation.

`app.ingestion_reconciliation(from, to)` : comptes par jour UTC, flux et site, et écarts journal/table cible,
sous la RLS de l'appelant (SECURITY INVOKER) ; lecture seule, 31 jours au plus.

`iot_wheel_measurement` reçoit le trigger d'ajout seul qui lui manquait (`mf_app` n'avait déjà ni UPDATE ni
DELETE ; le trigger protège aussi contre le propriétaire). Aucun chemin applicatif ne modifie ni ne supprime une
mesure ; aucune purge n'existe (DATA_CATALOG.md).

Revision ID: 0113
Revises: 0112
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0113"
down_revision = "0112"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE ingestion_journal (
  ingestion_journal_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid,
  flow text NOT NULL,
  channel text NOT NULL,
  source_ref uuid,
  device_ref text,
  contract_id text NOT NULL,
  contract_version integer NOT NULL,
  source_recorded_at timestamptz,
  received_at timestamptz NOT NULL,
  status text NOT NULL,
  reason_code text,
  dedup_key text,
  payload_digest text NOT NULL,
  target_table text,
  target_id uuid,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT fk_ingestion_journal_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id) ON DELETE RESTRICT,
  CONSTRAINT ck_ingestion_journal_flow CHECK (flow IN ('GPS_TRACKER', 'IOT_TPMS')),
  CONSTRAINT ck_ingestion_journal_channel CHECK (channel IN ('HTTP')),
  CONSTRAINT ck_ingestion_journal_device CHECK (device_ref IS NULL OR char_length(btrim(device_ref)) BETWEEN 1 AND 120),
  CONSTRAINT ck_ingestion_journal_contract CHECK (contract_id ~ '^[a-z0-9][a-z0-9.-]{1,62}$' AND contract_version >= 1),
  CONSTRAINT ck_ingestion_journal_times CHECK (
    isfinite(received_at) AND (source_recorded_at IS NULL OR isfinite(source_recorded_at))),
  CONSTRAINT ck_ingestion_journal_status CHECK (status IN ('ACCEPTED', 'DUPLICATE', 'REJECTED', 'QUARANTINED')),
  CONSTRAINT ck_ingestion_journal_reason CHECK (reason_code IN (
    'CONTRACT_INVALID', 'DEVICE_MISMATCH', 'SOURCE_INACTIVE', 'POSITION_INVALID', 'TIMESTAMP_TOO_OLD',
    'TIMESTAMP_FUTURE', 'TIMESTAMP_OUT_OF_WINDOW', 'BEFORE_BINDING_ACTIVATION', 'SEQUENCE_OUT_OF_ORDER',
    'DUPLICATE_SEQUENCE', 'DUPLICATE_DEVICE_TIME', 'DUPLICATE_EVENT', 'DUPLICATE_CONFLICT', 'SENSOR_UNKNOWN',
    'SENSOR_KIND_MISMATCH')),
  -- Une acceptation n'a pas de motif et désigne toujours la ligne produite ; toute autre issue a un motif.
  CONSTRAINT ck_ingestion_journal_outcome CHECK (
    (status = 'ACCEPTED' AND reason_code IS NULL AND target_id IS NOT NULL)
    OR (status <> 'ACCEPTED' AND reason_code IS NOT NULL)),
  CONSTRAINT ck_ingestion_journal_target CHECK (
    (target_table IS NULL AND target_id IS NULL)
    OR (target_id IS NOT NULL AND (
      (flow = 'GPS_TRACKER' AND target_table IN ('fleet_gps_position', 'fleet_gps_quarantined_position'))
      OR (flow = 'IOT_TPMS' AND target_table = 'iot_wheel_measurement')))),
  CONSTRAINT ck_ingestion_journal_dedup CHECK (dedup_key IS NULL OR char_length(dedup_key) BETWEEN 1 AND 250),
  CONSTRAINT ck_ingestion_journal_digest CHECK (payload_digest ~ '^[0-9a-f]{64}$')
);
CREATE INDEX ix_ingestion_journal_received ON ingestion_journal (tenant_id, received_at, flow);
CREATE INDEX ix_ingestion_journal_dedup ON ingestion_journal (tenant_id, flow, source_ref, dedup_key)
  WHERE dedup_key IS NOT NULL;
CREATE INDEX ix_ingestion_journal_target ON ingestion_journal (tenant_id, target_table, target_id)
  WHERE target_id IS NOT NULL;
SELECT app.apply_tenant_rls('ingestion_journal', 'SELECT, INSERT');
CREATE TRIGGER tg_ingestion_journal_append_only
  BEFORE UPDATE OR DELETE ON ingestion_journal
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();

CREATE TRIGGER tg_iot_wheel_measurement_append_only
  BEFORE UPDATE OR DELETE ON iot_wheel_measurement
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();

-- Réconciliation lecture seule : RLS de l'appelant (SECURITY INVOKER) et filtre explicite sur la société du
-- contexte ; sans contexte, aucune ligne. Jour = date UTC de réception (`received_at` est le même instant dans le
-- journal et dans la ligne produite). Les lignes cibles sont bornées par leur horodatage source (index existants) :
-- un point GPS accepté a au plus 24 h de retard et 2 min d'avance, une mesure TPMS au plus 7 jours (réglage
-- maximal `iot_maximum_age_seconds`) et 5 min d'avance.
CREATE FUNCTION app.ingestion_reconciliation(p_from date, p_to date)
RETURNS TABLE (
  day date, flow text, site_id uuid,
  accepted bigint, duplicate bigint, rejected bigint, quarantined bigint,
  target_rows bigint, accepted_missing_in_target bigint, target_rows_without_journal bigint
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
#variable_conflict use_column
DECLARE
  v_tenant uuid := app.current_tenant_id();
  v_start timestamptz;
  v_end timestamptz;
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 30 THEN
    RAISE EXCEPTION 'période de réconciliation invalide (31 jours au plus)' USING ERRCODE = '22023';
  END IF;
  IF v_tenant IS NULL THEN
    RETURN;
  END IF;
  v_start := p_from::timestamp AT TIME ZONE 'UTC';
  v_end := (p_to + 1)::timestamp AT TIME ZONE 'UTC';
  RETURN QUERY
  WITH journal AS (
    SELECT (j.received_at AT TIME ZONE 'UTC')::date AS d, j.flow AS f, j.site_id AS s,
           count(*) FILTER (WHERE j.status = 'ACCEPTED') AS acc,
           count(*) FILTER (WHERE j.status = 'DUPLICATE') AS dup,
           count(*) FILTER (WHERE j.status = 'REJECTED') AS rej,
           count(*) FILTER (WHERE j.status = 'QUARANTINED') AS qua,
           count(*) FILTER (WHERE j.status = 'ACCEPTED' AND (
             (j.target_table = 'fleet_gps_position' AND NOT EXISTS (
                SELECT 1 FROM fleet_gps_position p
                WHERE p.tenant_id = j.tenant_id AND p.gps_position_id = j.target_id))
             OR (j.target_table = 'iot_wheel_measurement' AND NOT EXISTS (
                SELECT 1 FROM iot_wheel_measurement m
                WHERE m.tenant_id = j.tenant_id AND m.measurement_id = j.target_id)))) AS miss
    FROM ingestion_journal j
    WHERE j.tenant_id = v_tenant AND j.received_at >= v_start AND j.received_at < v_end
    GROUP BY 1, 2, 3
  ), targets AS (
    SELECT (p.received_at AT TIME ZONE 'UTC')::date AS d, 'GPS_TRACKER'::text AS f, p.site_id AS s,
           count(*) AS n,
           count(*) FILTER (WHERE NOT EXISTS (
             SELECT 1 FROM ingestion_journal j
             WHERE j.tenant_id = p.tenant_id AND j.target_table = 'fleet_gps_position'
               AND j.target_id = p.gps_position_id)) AS orphan
    FROM fleet_gps_position p
    WHERE p.tenant_id = v_tenant AND p.source = 'TRACKER'
      AND p.recorded_at >= v_start - interval '1 day' AND p.recorded_at < v_end + interval '2 minutes'
      AND p.received_at >= v_start AND p.received_at < v_end
    GROUP BY 1, 2, 3
    UNION ALL
    SELECT (m.received_at AT TIME ZONE 'UTC')::date, 'IOT_TPMS'::text, m.site_id,
           count(*),
           count(*) FILTER (WHERE NOT EXISTS (
             SELECT 1 FROM ingestion_journal j
             WHERE j.tenant_id = m.tenant_id AND j.target_table = 'iot_wheel_measurement'
               AND j.target_id = m.measurement_id))
    FROM iot_wheel_measurement m
    WHERE m.tenant_id = v_tenant
      AND m.measured_at >= v_start - interval '7 days' AND m.measured_at < v_end + interval '5 minutes'
      AND m.received_at >= v_start AND m.received_at < v_end
    GROUP BY 1, 2, 3
  )
  SELECT coalesce(j.d, t.d), coalesce(j.f, t.f), coalesce(j.s, t.s),
         coalesce(j.acc, 0), coalesce(j.dup, 0), coalesce(j.rej, 0), coalesce(j.qua, 0),
         coalesce(t.n, 0), coalesce(j.miss, 0), coalesce(t.orphan, 0)
  FROM journal j
  FULL JOIN targets t ON t.d = j.d AND t.f = j.f AND t.s IS NOT DISTINCT FROM j.s
  ORDER BY 1, 2, 3;
END $$;
REVOKE ALL ON FUNCTION app.ingestion_reconciliation(date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.ingestion_reconciliation(date, date) TO mf_app;
"""

# Détruit le journal d'ingestion : refusé hors local/test/ci par guard_destructive.
DOWNGRADE = r"""
DROP FUNCTION app.ingestion_reconciliation(date, date);
DROP TRIGGER tg_iot_wheel_measurement_append_only ON iot_wheel_measurement;
DROP TABLE ingestion_journal;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
