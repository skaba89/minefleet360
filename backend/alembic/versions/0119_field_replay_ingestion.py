"""Journal d'ingestion étendu aux saisies terrain rejouées (FINAL99 P11-09).

Nouvelle famille de flux `FIELD_REPLAY` dans `ingestion_journal` (0113) : une ligne par envoi **authentifié et
autorisé** d'une saisie terrain portant `Idempotency-Key` (file hors ligne du navigateur), pour six créations :
pesée (`weighing_ticket`), incident HSE (`hse_incident`), inspection HSE (`hse_inspection`), signalement de panne
(`work_order`), sortie de carburant (`fuel_issue`), relevé de compteur (`vehicle_meter_reading`).

- Provenance : flux, contrat de la saisie (`field-<saisie>`, version 1), canal (`HTTP`, ou `BACKFILL` pour une
  acceptation reconstruite par la commande de rattrapage), horodatage métier saisi (`source_recorded_at`) et
  réception serveur (`received_at`, égal à `idempotency_record.created_at`).
- Clé de déduplication pseudonyme : `k:` + SHA-256 de « compte:clé » (aucun identifiant de compte en clair,
  aucune clé en clair) ; empreinte = `idempotency_record.request_hash` (méthode + chemin + corps ; le corps n'est
  jamais conservé). Pas d'appareil : le navigateur n'en transmet aucun, `device_ref` reste NULL.
- Issues : `ACCEPTED` (même transaction que la ligne métier), `DUPLICATE` (rejeu reconnu, ou pesée identique
  déjà enregistrée), `REJECTED` (motif normalisé), `QUARANTINED` (horodatage métier dans le futur : horloge du
  terminal suspecte, l'élément reste dans la file du terminal).
- Événements tardifs : `watermark_at` = plus grand horodatage métier déjà accepté pour (société, saisie, site)
  au moment de l'acceptation, lu dans le journal lui-même ; `late` = horodatage métier antérieur à ce repère.
  Aucun seuil : c'est un constat d'ordre, pas un refus.
- Une seule acceptation par ligne métier (index unique partiel) : la commande de rattrapage est idempotente.

`app.ingestion_reconciliation` (0113) est remplacée à l'identique pour les flux machine, plus le flux
`FIELD_REPLAY` : lignes métier créées sous une clé (`idempotency_record` finalisé en 201) comparées aux
acceptations journalisées. `app.field_replay_gaps(from, to)` liste les écarts ligne par ligne.
Tout s'exécute sous la RLS de l'appelant (SECURITY INVOKER), 31 jours au plus.

Aucune nouvelle table, aucune colonne de texte nouvelle, aucune donnée personnelle en clair ; aucune purge
(décisions de conservation en attente, voir 0117 et DATA_CATALOG.md).

Revision ID: 0119
Revises: 0117 (provisoire : 0118 est attribuée à P11-23 ; rattacher 0119 à 0118 à l'intégration)
"""

import re
from pathlib import Path

from app.core.migration_tools import guard_destructive, run_sql

revision = "0119"
down_revision = "0117"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE ingestion_journal
  ADD COLUMN watermark_at timestamptz,
  ADD COLUMN late boolean;

ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_flow;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_flow
  CHECK (flow IN ('GPS_TRACKER', 'IOT_TPMS', 'FIELD_REPLAY'));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_channel;
-- BACKFILL : acceptation reconstruite depuis `idempotency_record` par la commande de rattrapage.
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_channel CHECK (
  channel = 'HTTP' OR (channel = 'BACKFILL' AND flow = 'FIELD_REPLAY' AND status = 'ACCEPTED'));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_reason;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_reason CHECK (
  (flow <> 'FIELD_REPLAY' AND reason_code IN (
    'CONTRACT_INVALID', 'DEVICE_MISMATCH', 'SOURCE_INACTIVE', 'POSITION_INVALID', 'TIMESTAMP_TOO_OLD',
    'TIMESTAMP_FUTURE', 'TIMESTAMP_OUT_OF_WINDOW', 'BEFORE_BINDING_ACTIVATION', 'SEQUENCE_OUT_OF_ORDER',
    'DUPLICATE_SEQUENCE', 'DUPLICATE_DEVICE_TIME', 'DUPLICATE_EVENT', 'DUPLICATE_CONFLICT', 'SENSOR_UNKNOWN',
    'SENSOR_KIND_MISMATCH'))
  OR (flow = 'FIELD_REPLAY' AND reason_code IN (
    'DUPLICATE_KEY', 'DUPLICATE_CONTENT', 'IDEMPOTENCY_KEY_REUSED', 'IDEMPOTENCY_IN_PROGRESS',
    'VALIDATION_FAILED', 'REFERENCE_NOT_FOUND', 'ACCESS_DENIED', 'BUSINESS_CONFLICT', 'BUSINESS_RULE',
    'EVENT_TIME_FUTURE')));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_target;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_target CHECK (
  (target_table IS NULL AND target_id IS NULL)
  OR (target_id IS NOT NULL AND (
    (flow = 'GPS_TRACKER' AND target_table IN ('fleet_gps_position', 'fleet_gps_quarantined_position'))
    OR (flow = 'IOT_TPMS' AND target_table = 'iot_wheel_measurement')
    OR (flow = 'FIELD_REPLAY' AND target_table IN (
      'weighing_ticket', 'hse_incident', 'hse_inspection', 'work_order', 'fuel_issue',
      'vehicle_meter_reading')))));
-- Saisie terrain : pas d'appareil ni de source machine ; la clé et l'horodatage métier sont toujours connus
-- d'une acceptation en direct.
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_field CHECK (
  flow <> 'FIELD_REPLAY' OR (
    device_ref IS NULL AND source_ref IS NULL AND dedup_key ~ '^k:[0-9a-f]{64}$'
    AND (status <> 'ACCEPTED' OR target_table IS NOT NULL)
    AND (channel = 'BACKFILL' OR status <> 'ACCEPTED'
         OR (source_recorded_at IS NOT NULL AND late IS NOT NULL))));
-- Tardif : constat d'ordre par rapport au repère, posé seulement sur une acceptation de saisie terrain.
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_late CHECK (
  (late IS NULL AND watermark_at IS NULL)
  OR (flow = 'FIELD_REPLAY' AND status = 'ACCEPTED' AND late IS NOT NULL AND source_recorded_at IS NOT NULL
      AND (watermark_at IS NULL OR isfinite(watermark_at))
      AND late = (watermark_at IS NOT NULL AND source_recorded_at < watermark_at)));

-- Une seule acceptation par ligne métier : rattrapage idempotent (ON CONFLICT DO NOTHING).
CREATE UNIQUE INDEX uq_ingestion_journal_field_target ON ingestion_journal (tenant_id, target_table, target_id)
  WHERE flow = 'FIELD_REPLAY' AND status = 'ACCEPTED';
-- Repère des tardifs : plus grand horodatage métier accepté par (société, saisie, site).
CREATE INDEX ix_ingestion_journal_field_watermark
  ON ingestion_journal (tenant_id, target_table, site_id, source_recorded_at)
  WHERE flow = 'FIELD_REPLAY' AND status = 'ACCEPTED';
-- Réconciliation : lignes métier créées sous une clé, par instant de réception.
CREATE INDEX ix_idempotency_record_completed
  ON idempotency_record (tenant_id, created_at) WHERE state = 'COMPLETED';

-- Site de la ligne métier d'une saisie terrain, NULL si elle n'existe pas (ou n'est pas visible) ; RLS de
-- l'appelant et filtre explicite sur la société du contexte.
CREATE FUNCTION app.field_replay_target_site(p_table text, p_id uuid)
RETURNS uuid LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
DECLARE
  v_tenant uuid := app.current_tenant_id();
BEGIN
  RETURN CASE p_table
    WHEN 'weighing_ticket' THEN (SELECT x.site_id FROM weighing_ticket x
      WHERE x.tenant_id = v_tenant AND x.weighing_ticket_id = p_id)
    WHEN 'hse_incident' THEN (SELECT x.site_id FROM hse_incident x
      WHERE x.tenant_id = v_tenant AND x.hse_incident_id = p_id)
    WHEN 'hse_inspection' THEN (SELECT x.site_id FROM hse_inspection x
      WHERE x.tenant_id = v_tenant AND x.hse_inspection_id = p_id)
    WHEN 'work_order' THEN (SELECT x.site_id FROM work_order x
      WHERE x.tenant_id = v_tenant AND x.work_order_id = p_id)
    WHEN 'fuel_issue' THEN (SELECT x.site_id FROM fuel_issue x
      WHERE x.tenant_id = v_tenant AND x.fuel_issue_id = p_id)
    WHEN 'vehicle_meter_reading' THEN (SELECT x.site_id FROM vehicle_meter_reading x
      WHERE x.tenant_id = v_tenant AND x.vehicle_meter_reading_id = p_id)
  END;
END $$;
REVOKE ALL ON FUNCTION app.field_replay_target_site(text, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.field_replay_target_site(text, uuid) TO mf_app;

-- Lignes métier créées sous une clé de rejeu (clé finalisée en 201), reçues dans [p_start ; p_end[.
-- Chemin et type de ressource fixés : une note d'avancement (`/work-orders/{id}/progress`, 200) n'en est pas.
CREATE FUNCTION app.field_replay_keyed_rows(p_start timestamptz, p_end timestamptz)
RETURNS TABLE (
  target_table text, target_id uuid, site_id uuid, received_at timestamptz, dedup_key text, payload_digest text
)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
  SELECT k.target_table, r.resource_id, app.field_replay_target_site(k.target_table, r.resource_id),
         r.created_at,
         'k:' || encode(sha256(convert_to(r.user_account_id::text || ':' || r.idempotency_key, 'UTF8')), 'hex'),
         encode(r.request_hash, 'hex')
  FROM idempotency_record r
  JOIN (VALUES ('POST', '/weighing-tickets', 'weighing_ticket'),
               ('POST', '/hse/incidents', 'hse_incident'),
               ('POST', '/hse/inspections', 'hse_inspection'),
               ('POST', '/work-orders', 'work_order'),
               ('POST', '/fuel/issues', 'fuel_issue'),
               ('POST', '/vehicles/{vehicle_id}/meter-readings', 'vehicle_meter_reading'))
       AS k(method, path, target_table)
    ON k.method = r.request_method AND k.path = r.request_path AND k.target_table = r.resource_type
  WHERE r.tenant_id = app.current_tenant_id() AND r.state = 'COMPLETED' AND r.response_status = 201
    AND r.created_at >= p_start AND r.created_at < p_end
$$;
REVOKE ALL ON FUNCTION app.field_replay_keyed_rows(timestamptz, timestamptz) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.field_replay_keyed_rows(timestamptz, timestamptz) TO mf_app;

-- Réconciliation 0113, flux machine inchangés, plus le flux FIELD_REPLAY.
DROP FUNCTION app.ingestion_reconciliation(date, date);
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
                WHERE m.tenant_id = j.tenant_id AND m.measurement_id = j.target_id))
             OR (j.flow = 'FIELD_REPLAY'
                 AND app.field_replay_target_site(j.target_table, j.target_id) IS NULL))) AS miss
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
    UNION ALL
    -- Saisies terrain : seules les lignes métier visibles comptent (une ligne disparue est un écart côté
    -- journal, `accepted_missing_in_target`).
    SELECT (k.received_at AT TIME ZONE 'UTC')::date, 'FIELD_REPLAY'::text, k.site_id,
           count(*),
           count(*) FILTER (WHERE NOT EXISTS (
             SELECT 1 FROM ingestion_journal j
             WHERE j.tenant_id = v_tenant AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED'
               AND j.target_table = k.target_table AND j.target_id = k.target_id))
    FROM app.field_replay_keyed_rows(v_start, v_end) k
    WHERE k.site_id IS NOT NULL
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

-- Écarts des saisies terrain, ligne par ligne, par jour UTC de réception :
-- ACCEPTED_MISSING_IN_TARGET : acceptation journalisée dont la ligne métier n'existe plus ;
-- TARGET_WITHOUT_JOURNAL : ligne métier créée sous une clé sans acceptation journalisée.
CREATE FUNCTION app.field_replay_gaps(p_from date, p_to date)
RETURNS TABLE (day date, gap text, target_table text, target_id uuid, site_id uuid)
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
  SELECT (j.received_at AT TIME ZONE 'UTC')::date, 'ACCEPTED_MISSING_IN_TARGET'::text, j.target_table,
         j.target_id, j.site_id
  FROM ingestion_journal j
  WHERE j.tenant_id = v_tenant AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED'
    AND j.received_at >= v_start AND j.received_at < v_end
    AND app.field_replay_target_site(j.target_table, j.target_id) IS NULL
  UNION ALL
  SELECT (k.received_at AT TIME ZONE 'UTC')::date, 'TARGET_WITHOUT_JOURNAL'::text, k.target_table,
         k.target_id, k.site_id
  FROM app.field_replay_keyed_rows(v_start, v_end) k
  WHERE k.site_id IS NOT NULL AND NOT EXISTS (
    SELECT 1 FROM ingestion_journal j
    WHERE j.tenant_id = v_tenant AND j.flow = 'FIELD_REPLAY' AND j.status = 'ACCEPTED'
      AND j.target_table = k.target_table AND j.target_id = k.target_id)
  ORDER BY 1, 2, 3, 4;
END $$;
REVOKE ALL ON FUNCTION app.field_replay_gaps(date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.field_replay_gaps(date, date) TO mf_app;
"""


def _reconciliation_0113() -> str:
    """Définition d'origine de `app.ingestion_reconciliation`, relue dans 0113 (une seule source)."""
    source = (Path(__file__).with_name("0113_ingestion_journal.py")).read_text(encoding="utf-8")
    match = re.search(
        r"CREATE FUNCTION app\.ingestion_reconciliation.*?TO mf_app;\n", source, flags=re.DOTALL
    )
    if match is None:  # pragma: no cover - garde-fou si 0113 était réécrite
        raise RuntimeError("définition 0113 de app.ingestion_reconciliation introuvable")
    return match.group(0)


# Retour arrière destructif (refusé hors local/test/ci) : les lignes FIELD_REPLAY sont supprimées, sinon les
# contraintes d'origine ne peuvent pas être remises. Le trigger d'ajout seul et la RLS forcée sont levés le
# temps de la suppression, dans la transaction de migration, puis rétablis.
DOWNGRADE_HEAD = r"""
DROP FUNCTION app.field_replay_gaps(date, date);
DROP FUNCTION app.ingestion_reconciliation(date, date);
DROP FUNCTION app.field_replay_keyed_rows(timestamptz, timestamptz);
DROP FUNCTION app.field_replay_target_site(text, uuid);
DROP INDEX ix_idempotency_record_completed;
DROP INDEX ix_ingestion_journal_field_watermark;
DROP INDEX uq_ingestion_journal_field_target;
ALTER TABLE ingestion_journal NO FORCE ROW LEVEL SECURITY;
ALTER TABLE ingestion_journal DISABLE TRIGGER tg_ingestion_journal_append_only;
DELETE FROM ingestion_journal WHERE flow = 'FIELD_REPLAY';
ALTER TABLE ingestion_journal ENABLE TRIGGER tg_ingestion_journal_append_only;
ALTER TABLE ingestion_journal FORCE ROW LEVEL SECURITY;
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_late;
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_field;
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_target;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_target CHECK (
  (target_table IS NULL AND target_id IS NULL)
  OR (target_id IS NOT NULL AND (
    (flow = 'GPS_TRACKER' AND target_table IN ('fleet_gps_position', 'fleet_gps_quarantined_position'))
    OR (flow = 'IOT_TPMS' AND target_table = 'iot_wheel_measurement'))));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_reason;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_reason CHECK (reason_code IN (
  'CONTRACT_INVALID', 'DEVICE_MISMATCH', 'SOURCE_INACTIVE', 'POSITION_INVALID', 'TIMESTAMP_TOO_OLD',
  'TIMESTAMP_FUTURE', 'TIMESTAMP_OUT_OF_WINDOW', 'BEFORE_BINDING_ACTIVATION', 'SEQUENCE_OUT_OF_ORDER',
  'DUPLICATE_SEQUENCE', 'DUPLICATE_DEVICE_TIME', 'DUPLICATE_EVENT', 'DUPLICATE_CONFLICT', 'SENSOR_UNKNOWN',
  'SENSOR_KIND_MISMATCH'));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_channel;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_channel CHECK (channel IN ('HTTP'));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_flow;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_flow
  CHECK (flow IN ('GPS_TRACKER', 'IOT_TPMS'));
ALTER TABLE ingestion_journal DROP COLUMN late, DROP COLUMN watermark_at;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE_HEAD + _reconciliation_0113())
