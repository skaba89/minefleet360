"""Journal d'ingestion étendu aux événements de mission et aux notes d'atelier rejoués (FINAL99 P12-11).

Même famille de flux que 0119 (`FIELD_REPLAY`), deux contrats de plus :

- `field-mission-event` : événement ou étape de mission portant `client_event_id` (file hors ligne du terminal,
  saisie différée, ou envoi en ligne avec identifiant client). Ligne cible : `mission_event`. Clé de
  déduplication pseudonyme `e:` + SHA-256 de l'identifiant client (unique par société, contrainte
  `uq_me_client_event`) ; empreinte = SHA-256 de « mission:type:identifiant », ce que le serveur compare pour
  reconnaître un renvoi (l'heure déclarée d'un renvoi est ignorée par le service).
- `field-work-order-note` : note d'avancement d'atelier (`POST /work-orders/{id}/progress`, action `NOTE`) sous
  `Idempotency-Key`. Ligne cible : l'événement `NOTED` de `work_order_event` créé dans la transaction. Clé
  `k:` + SHA-256 de « compte:clé » et empreinte = `idempotency_record.request_hash`, comme 0119.

Issues, repère des tardifs (par société, table cible et site, sans seuil) et quarantaine : sémantique de 0119.
Fonctions de 0119 remplacées à signature identique (`CREATE OR REPLACE`) : site d'une ligne cible, lignes créées
sous une clé, réconciliation agrégée, écarts ligne par ligne. Une note dont l'événement ne peut pas être désigné
sans ambiguïté depuis `idempotency_record` (rattrapage) garde `target_id` NULL : rien n'est deviné.

Aucune nouvelle table, aucune colonne nouvelle, aucune donnée personnelle en clair, aucune purge.

Revision ID: 0120
Revises: 0119
"""

import re
from pathlib import Path

from app.core.migration_tools import guard_destructive, run_sql

revision = "0120"
down_revision = "0119"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_target;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_target CHECK (
  (target_table IS NULL AND target_id IS NULL)
  OR (target_id IS NOT NULL AND (
    (flow = 'GPS_TRACKER' AND target_table IN ('fleet_gps_position', 'fleet_gps_quarantined_position'))
    OR (flow = 'IOT_TPMS' AND target_table = 'iot_wheel_measurement')
    OR (flow = 'FIELD_REPLAY' AND target_table IN (
      'weighing_ticket', 'hse_incident', 'hse_inspection', 'work_order', 'fuel_issue',
      'vehicle_meter_reading', 'mission_event', 'work_order_event')))));
-- Clé pseudonyme : `e:` pour un identifiant client d'événement de mission, `k:` (compte:clé) sinon.
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_field;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_field CHECK (
  flow <> 'FIELD_REPLAY' OR (
    device_ref IS NULL AND source_ref IS NULL
    AND dedup_key ~ CASE WHEN contract_id = 'field-mission-event' THEN '^e:[0-9a-f]{64}$'
                         ELSE '^k:[0-9a-f]{64}$' END
    AND (status <> 'ACCEPTED' OR target_table IS NOT NULL)
    AND (channel = 'BACKFILL' OR status <> 'ACCEPTED'
         OR (source_recorded_at IS NOT NULL AND late IS NOT NULL))));
-- Contrat connu et cohérent avec la table cible (une note d'atelier désigne un événement NOTED).
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_field_contract CHECK (
  flow <> 'FIELD_REPLAY' OR (
    contract_id IN ('field-weighing-ticket', 'field-hse-incident', 'field-hse-inspection', 'field-work-order',
                    'field-fuel-issue', 'field-vehicle-meter-reading', 'field-mission-event',
                    'field-work-order-note')
    AND (target_table IS NULL OR contract_id = CASE target_table
           WHEN 'work_order_event' THEN 'field-work-order-note'
           ELSE 'field-' || replace(target_table, '_', '-') END)));

-- Réconciliation et rattrapage : événements de mission sous identifiant client, par instant d'enregistrement.
CREATE INDEX ix_me_client_event_recorded ON mission_event (tenant_id, recorded_at)
  WHERE client_event_id IS NOT NULL;

CREATE OR REPLACE FUNCTION app.field_replay_target_site(p_table text, p_id uuid)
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
    WHEN 'mission_event' THEN (SELECT m.site_id FROM mission_event x
      JOIN mission m ON m.tenant_id = x.tenant_id AND m.mission_id = x.mission_id
      WHERE x.tenant_id = v_tenant AND x.mission_event_id = p_id)
    WHEN 'work_order_event' THEN (SELECT o.site_id FROM work_order_event x
      JOIN work_order o ON o.tenant_id = x.tenant_id AND o.work_order_id = x.work_order_id
      WHERE x.tenant_id = v_tenant AND x.work_order_event_id = p_id)
  END;
END $$;

-- Lignes créées sous une clé de rejeu, reçues dans [p_start ; p_end[ : six créations (0119), événements de mission
-- sous identifiant client, notes d'atelier sous clé (événement NOTED du même compte sur le même ordre, entre la
-- réservation et la finalisation de la clé ; NULL si aucun ou plusieurs : jamais deviné).
CREATE OR REPLACE FUNCTION app.field_replay_keyed_rows(p_start timestamptz, p_end timestamptz)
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
  UNION ALL
  SELECT 'mission_event'::text, e.mission_event_id, m.site_id, e.recorded_at,
         'e:' || encode(sha256(convert_to(e.client_event_id::text, 'UTF8')), 'hex'),
         encode(sha256(convert_to(
           e.mission_id::text || ':' || e.event_type || ':' || e.client_event_id::text, 'UTF8')), 'hex')
  FROM mission_event e
  JOIN mission m ON m.tenant_id = e.tenant_id AND m.mission_id = e.mission_id
  WHERE e.tenant_id = app.current_tenant_id() AND e.client_event_id IS NOT NULL
    AND e.recorded_at >= p_start AND e.recorded_at < p_end
  UNION ALL
  SELECT 'work_order_event'::text, n.event_id, o.site_id, r.created_at,
         'k:' || encode(sha256(convert_to(r.user_account_id::text || ':' || r.idempotency_key, 'UTF8')), 'hex'),
         encode(r.request_hash, 'hex')
  FROM idempotency_record r
  LEFT JOIN work_order o ON o.tenant_id = r.tenant_id AND o.work_order_id = r.resource_id
  LEFT JOIN LATERAL (
    SELECT CASE WHEN count(*) = 1 THEN (array_agg(x.work_order_event_id))[1] END AS event_id
    FROM work_order_event x
    WHERE x.tenant_id = r.tenant_id AND x.work_order_id = r.resource_id AND x.event_type = 'NOTED'
      AND x.actor_user_id = r.user_account_id AND x.occurred_at >= r.created_at
      AND x.occurred_at <= r.completed_at
  ) n ON true
  WHERE r.tenant_id = app.current_tenant_id() AND r.state = 'COMPLETED' AND r.response_status = 200
    AND r.request_method = 'POST' AND r.resource_type = 'work_order'
    AND r.request_path = '/work-orders/' || r.resource_id::text || '/progress'
    AND r.created_at >= p_start AND r.created_at < p_end
$$;

-- Réconciliation 0119, inchangée sauf l'appariement d'une note d'atelier : par ligne cible, ou par clé quand
-- l'événement n'a pas pu être désigné depuis la clé.
CREATE OR REPLACE FUNCTION app.ingestion_reconciliation(p_from date, p_to date)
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
               AND j.target_table = k.target_table
               AND (j.target_id = k.target_id
                    OR (k.target_table = 'work_order_event' AND j.dedup_key = k.dedup_key))))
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

-- Écarts ligne par ligne (0119), étendus aux deux nouveaux contrats ; `target_id` NULL pour une note dont
-- l'événement n'a pas pu être désigné.
CREATE OR REPLACE FUNCTION app.field_replay_gaps(p_from date, p_to date)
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
      AND j.target_table = k.target_table
      AND (j.target_id = k.target_id
           OR (k.target_table = 'work_order_event' AND j.dedup_key = k.dedup_key)))
  ORDER BY 1, 2, 3, 4;
END $$;
"""

_FUNCTIONS_0119 = (
    "field_replay_target_site",
    "field_replay_keyed_rows",
    "ingestion_reconciliation",
    "field_replay_gaps",
)


def _functions_0119() -> str:
    """Définitions 0119 des quatre fonctions remplacées, relues dans 0119 (une seule source)."""
    source = (Path(__file__).with_name("0119_field_replay_ingestion.py")).read_text(encoding="utf-8")
    upgrade = source.split('UPGRADE = r"""', 1)[1].split('"""', 1)[0]
    blocks = []
    for name in _FUNCTIONS_0119:
        match = re.search(rf"CREATE FUNCTION app\.{name}\(.*?\$\$;\n", upgrade, flags=re.DOTALL)
        if match is None:  # pragma: no cover - garde-fou si 0119 était réécrite
            raise RuntimeError(f"définition 0119 de app.{name} introuvable")
        blocks.append(match.group(0).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    return "\n".join(blocks)


# Retour arrière destructif (refusé hors local/test/ci) : les lignes des deux nouveaux contrats sont supprimées,
# sinon les contraintes de 0119 ne peuvent pas être remises. Trigger d'ajout seul et RLS forcée levés le temps de
# la suppression, dans la transaction de migration, puis rétablis. Les lignes de 0119 sont conservées.
DOWNGRADE_HEAD = r"""
DROP INDEX ix_me_client_event_recorded;
ALTER TABLE ingestion_journal NO FORCE ROW LEVEL SECURITY;
ALTER TABLE ingestion_journal DISABLE TRIGGER tg_ingestion_journal_append_only;
DELETE FROM ingestion_journal
 WHERE flow = 'FIELD_REPLAY' AND contract_id IN ('field-mission-event', 'field-work-order-note');
ALTER TABLE ingestion_journal ENABLE TRIGGER tg_ingestion_journal_append_only;
ALTER TABLE ingestion_journal FORCE ROW LEVEL SECURITY;
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_field_contract;
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_field;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_field CHECK (
  flow <> 'FIELD_REPLAY' OR (
    device_ref IS NULL AND source_ref IS NULL AND dedup_key ~ '^k:[0-9a-f]{64}$'
    AND (status <> 'ACCEPTED' OR target_table IS NOT NULL)
    AND (channel = 'BACKFILL' OR status <> 'ACCEPTED'
         OR (source_recorded_at IS NOT NULL AND late IS NOT NULL))));
ALTER TABLE ingestion_journal DROP CONSTRAINT ck_ingestion_journal_target;
ALTER TABLE ingestion_journal ADD CONSTRAINT ck_ingestion_journal_target CHECK (
  (target_table IS NULL AND target_id IS NULL)
  OR (target_id IS NOT NULL AND (
    (flow = 'GPS_TRACKER' AND target_table IN ('fleet_gps_position', 'fleet_gps_quarantined_position'))
    OR (flow = 'IOT_TPMS' AND target_table = 'iot_wheel_measurement')
    OR (flow = 'FIELD_REPLAY' AND target_table IN (
      'weighing_ticket', 'hse_incident', 'hse_inspection', 'work_order', 'fuel_issue',
      'vehicle_meter_reading')))));
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE_HEAD + _functions_0119())
