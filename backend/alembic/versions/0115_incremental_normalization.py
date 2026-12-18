"""Normalisation incrémentale, première tranche (FINAL99 P9-06) : GPS et pesées.

Trois tables sous RLS forcée, sans nouvel outil (ni dbt, ni file de messages, ni orchestrateur) :

- `normalization_watermark` : repère de traitement par société et par flux (`GPS_POSITION`, `WEIGHING_TICKET`),
  version de règle, curseur (instant serveur + identifiant de la ligne source), horizon et bilan de la dernière
  exécution. Mis à jour dans la **même transaction** que le lot normalisé : une reprise après échec repart du
  dernier lot validé, sans double comptage (les lignes normalisées sont indexées par la ligne source).
- `gps_position_normalized` : une ligne par position (`fleet_gps_position`), sans coordonnées : qualité du point
  selon les règles de `app/fleet/gps_history.py::classify` appliquées en chaîne dans l'ordre d'enregistrement,
  point retenu précédent, durée et longueur du segment, trou de signal, arrivée hors ordre, retard de réception.
  Clé étrangère `ON DELETE CASCADE` vers la position : une purge de rétention emporte la ligne dérivée.
- `weighing_ticket_normalized` : une ligne par ticket de pesée : statut résolu (VALID, PENDING_APPROVAL, VOIDED)
  depuis les décisions, chaîne de corrections résolue (ticket d'origine, rang, ticket remplaçant), drapeau
  « compte comme mesuré ».

Chaque ligne normalisée porte sa provenance : identifiant de la ligne source (clé primaire et étrangère) et
version de règle. `mf_app` : SELECT, INSERT, UPDATE ; aucune suppression applicative.

Index de curseur : `fleet_gps_position (tenant_id, received_at, gps_position_id)` et index des instants serveur
des pesées. Construits sans CONCURRENTLY (transaction Alembic) : sur un gros volume de positions, la construction
bloque les insertions GPS le temps du build (durée NON MESURÉE sur des volumes réels, voir
DATA_ENGINEERING_ARCHITECTURE.md §9).

`app.normalization_reconciliation(from, to)` : comptes source ↔ normalisé par jour UTC, flux et site, sous la RLS
de l'appelant (SECURITY INVOKER), 31 jours au plus, sur le modèle de `app.ingestion_reconciliation` (0113).

Revision ID: 0115
Revises: 0114
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE normalization_watermark (
  tenant_id uuid NOT NULL,
  flow text NOT NULL,
  rule_version text NOT NULL,
  cursor_at timestamptz,
  cursor_id uuid,
  horizon_at timestamptz,
  last_run_started_at timestamptz,
  last_run_finished_at timestamptz,
  last_run_status text,
  last_run_rows integer NOT NULL DEFAULT 0,
  last_error_code text,
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_normalization_watermark PRIMARY KEY (tenant_id, flow),
  CONSTRAINT fk_normalization_watermark_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id)
    ON DELETE RESTRICT,
  CONSTRAINT ck_normalization_watermark_flow CHECK (flow IN ('GPS_POSITION', 'WEIGHING_TICKET')),
  CONSTRAINT ck_normalization_watermark_rule CHECK (rule_version ~ '^[a-z0-9][a-z0-9.-]{1,40}$'),
  CONSTRAINT ck_normalization_watermark_cursor CHECK ((cursor_at IS NULL) = (cursor_id IS NULL)),
  CONSTRAINT ck_normalization_watermark_status CHECK (
    last_run_status IS NULL OR last_run_status IN ('UP_TO_DATE', 'PARTIAL', 'FAILED')),
  CONSTRAINT ck_normalization_watermark_rows CHECK (last_run_rows >= 0),
  -- Code d'erreur seulement (SQLSTATE ou nom de classe), jamais un message ni une valeur.
  CONSTRAINT ck_normalization_watermark_error CHECK (
    last_error_code IS NULL OR last_error_code ~ '^[A-Za-z0-9_]{1,64}$')
);
SELECT app.apply_tenant_rls('normalization_watermark', 'SELECT, INSERT, UPDATE');

CREATE TABLE gps_position_normalized (
  tenant_id uuid NOT NULL,
  gps_position_id uuid NOT NULL,
  vehicle_id uuid NOT NULL,
  site_id uuid NOT NULL,
  source text NOT NULL,
  recorded_at timestamptz NOT NULL,
  received_at timestamptz NOT NULL,
  delay_s integer NOT NULL,
  quality text NOT NULL,
  arrived_out_of_order boolean NOT NULL,
  prev_retained_position_id uuid,
  segment_s double precision,
  segment_m double precision,
  gap_before boolean NOT NULL,
  rule_version text NOT NULL,
  normalized_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_gps_position_normalized PRIMARY KEY (tenant_id, gps_position_id),
  CONSTRAINT fk_gpn__position FOREIGN KEY (tenant_id, gps_position_id)
    REFERENCES fleet_gps_position (tenant_id, gps_position_id) ON DELETE CASCADE,
  CONSTRAINT ck_gpn_quality CHECK (
    quality IN ('OK', 'IMPRECISE', 'DUPLICATE_TIME', 'OUT_OF_ORDER', 'IMPLAUSIBLE_JUMP')),
  -- Un segment n'existe que pour un point retenu, depuis le point retenu précédent, hors trou de signal.
  CONSTRAINT ck_gpn_segment CHECK (
    (segment_s IS NULL AND segment_m IS NULL)
    OR (quality = 'OK' AND prev_retained_position_id IS NOT NULL AND NOT gap_before
        AND segment_s > 0 AND segment_m >= 0)),
  CONSTRAINT ck_gpn_rule CHECK (rule_version ~ '^[a-z0-9][a-z0-9.-]{1,40}$')
);
CREATE INDEX ix_gpn_vehicle_time ON gps_position_normalized (tenant_id, vehicle_id, recorded_at, gps_position_id);
CREATE INDEX ix_gpn_site_time ON gps_position_normalized (tenant_id, site_id, recorded_at);
SELECT app.apply_tenant_rls('gps_position_normalized', 'SELECT, INSERT, UPDATE');
-- Curseur du traitement incrémental : ordre de réception serveur.
CREATE INDEX ix_fgp_received ON fleet_gps_position (tenant_id, received_at, gps_position_id);

CREATE TABLE weighing_ticket_normalized (
  tenant_id uuid NOT NULL,
  weighing_ticket_id uuid NOT NULL,
  site_id uuid NOT NULL,
  mission_id uuid NOT NULL,
  rotation_id uuid NOT NULL,
  vehicle_id uuid NOT NULL,
  weighed_at timestamptz NOT NULL,
  recorded_at timestamptz NOT NULL,
  source text NOT NULL,
  net_kg integer NOT NULL,
  status text NOT NULL,
  counts_as_measured boolean NOT NULL,
  root_ticket_id uuid NOT NULL,
  correction_rank integer NOT NULL,
  replaced_by_ticket_id uuid,
  last_change_at timestamptz NOT NULL,
  rule_version text NOT NULL,
  normalized_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT pk_weighing_ticket_normalized PRIMARY KEY (tenant_id, weighing_ticket_id),
  CONSTRAINT fk_wtn__ticket FOREIGN KEY (tenant_id, weighing_ticket_id)
    REFERENCES weighing_ticket (tenant_id, weighing_ticket_id) ON DELETE CASCADE,
  CONSTRAINT ck_wtn_status CHECK (status IN ('VALID', 'PENDING_APPROVAL', 'VOIDED')),
  CONSTRAINT ck_wtn_measured CHECK (counts_as_measured = (status = 'VALID')),
  CONSTRAINT ck_wtn_chain CHECK (
    correction_rank >= 0 AND (correction_rank = 0) = (root_ticket_id = weighing_ticket_id)),
  CONSTRAINT ck_wtn_rule CHECK (rule_version ~ '^[a-z0-9][a-z0-9.-]{1,40}$')
);
CREATE INDEX ix_wtn_site_day ON weighing_ticket_normalized (tenant_id, site_id, weighed_at);
CREATE INDEX ix_wtn_root ON weighing_ticket_normalized (tenant_id, root_ticket_id);
SELECT app.apply_tenant_rls('weighing_ticket_normalized', 'SELECT, INSERT, UPDATE');
CREATE INDEX ix_wt_recorded ON weighing_ticket (tenant_id, recorded_at, weighing_ticket_id);
CREATE INDEX ix_wtd_decided ON weighing_ticket_decision (tenant_id, decided_at, weighing_ticket_id);

-- Réconciliation lecture seule, par jour UTC de l'instant métier (enregistrement GPS, pesée), flux et site.
-- pending_rows : ligne source sans ligne normalisée, postérieure au curseur (pas encore due) ;
-- missing_rows : ligne source sans ligne normalisée, antérieure ou égale au curseur (écart à examiner) ;
-- stale_rows : ligne normalisée d'une autre version de règle, ou pesée dont le statut a changé depuis ;
-- kept_rows : points retenus (GPS) ou pesées comptées comme mesurées (normalisé).
CREATE FUNCTION app.normalization_reconciliation(p_from date, p_to date)
RETURNS TABLE (
  day date, flow text, site_id uuid,
  source_rows bigint, normalized_rows bigint, pending_rows bigint, missing_rows bigint,
  stale_rows bigint, kept_rows bigint
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
#variable_conflict use_column
DECLARE
  v_tenant uuid := app.current_tenant_id();
  v_start timestamptz;
  v_end timestamptz;
  g record;
  w record;
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 30 THEN
    RAISE EXCEPTION 'période de réconciliation invalide (31 jours au plus)' USING ERRCODE = '22023';
  END IF;
  IF v_tenant IS NULL THEN
    RETURN;
  END IF;
  v_start := p_from::timestamp AT TIME ZONE 'UTC';
  v_end := (p_to + 1)::timestamp AT TIME ZONE 'UTC';
  SELECT * INTO g FROM normalization_watermark x WHERE x.tenant_id = v_tenant AND x.flow = 'GPS_POSITION';
  SELECT * INTO w FROM normalization_watermark x WHERE x.tenant_id = v_tenant AND x.flow = 'WEIGHING_TICKET';
  RETURN QUERY
  SELECT (p.recorded_at AT TIME ZONE 'UTC')::date, 'GPS_POSITION'::text, p.site_id,
         count(*),
         count(n.gps_position_id),
         count(*) FILTER (WHERE n.gps_position_id IS NULL AND (g.cursor_at IS NULL
           OR (p.received_at, p.gps_position_id) > (g.cursor_at, g.cursor_id))),
         count(*) FILTER (WHERE n.gps_position_id IS NULL AND g.cursor_at IS NOT NULL
           AND (p.received_at, p.gps_position_id) <= (g.cursor_at, g.cursor_id)),
         count(*) FILTER (WHERE n.gps_position_id IS NOT NULL AND n.rule_version <> g.rule_version),
         count(*) FILTER (WHERE n.quality = 'OK')
  FROM fleet_gps_position p
  LEFT JOIN gps_position_normalized n
    ON n.tenant_id = p.tenant_id AND n.gps_position_id = p.gps_position_id
  WHERE p.tenant_id = v_tenant AND p.recorded_at >= v_start AND p.recorded_at < v_end
  GROUP BY 1, 2, 3
  UNION ALL
  SELECT (t.weighed_at AT TIME ZONE 'UTC')::date, 'WEIGHING_TICKET'::text, t.site_id,
         count(*),
         count(n.weighing_ticket_id),
         count(*) FILTER (WHERE n.weighing_ticket_id IS NULL AND (w.cursor_at IS NULL
           OR (t.recorded_at, t.weighing_ticket_id) > (w.cursor_at, w.cursor_id))),
         count(*) FILTER (WHERE n.weighing_ticket_id IS NULL AND w.cursor_at IS NOT NULL
           AND (t.recorded_at, t.weighing_ticket_id) <= (w.cursor_at, w.cursor_id)),
         count(*) FILTER (WHERE n.weighing_ticket_id IS NOT NULL AND (n.rule_version <> w.rule_version
           OR n.status <> CASE
             WHEN EXISTS (SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id
                            AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'VOIDED')
               THEN 'VOIDED'
             WHEN t.source = 'MANUAL_DEGRADED' AND NOT EXISTS (
                    SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id
                      AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'APPROVED')
               THEN 'PENDING_APPROVAL'
             ELSE 'VALID' END)),
         count(*) FILTER (WHERE n.counts_as_measured)
  FROM weighing_ticket t
  LEFT JOIN weighing_ticket_normalized n
    ON n.tenant_id = t.tenant_id AND n.weighing_ticket_id = t.weighing_ticket_id
  WHERE t.tenant_id = v_tenant AND t.weighed_at >= v_start AND t.weighed_at < v_end
  GROUP BY 1, 2, 3
  ORDER BY 1, 2, 3;
END $$;
REVOKE ALL ON FUNCTION app.normalization_reconciliation(date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.normalization_reconciliation(date, date) TO mf_app;
"""

# Détruit des données dérivées (recalculables depuis les sources) : refusé hors local/test/ci.
DOWNGRADE = r"""
DROP FUNCTION app.normalization_reconciliation(date, date);
DROP INDEX ix_wtd_decided;
DROP INDEX ix_wt_recorded;
DROP TABLE weighing_ticket_normalized;
DROP INDEX ix_fgp_received;
DROP TABLE gps_position_normalized;
DROP TABLE normalization_watermark;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
