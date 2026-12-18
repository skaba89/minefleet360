"""Premiers data marts industriels (FINAL99 P9-07) : vues sous la RLS de l'appelant, aucune table.

Couche « data marts » de DATA_ENGINEERING_ARCHITECTURE.md §10. Aucune donnée copiée, aucun nouvel outil :

- dimensions : `mart_dim_site` (fuseau effectif : site, sinon société), `mart_dim_vehicle` (site **actuel**,
  catégorie, propriété, dates de service), `mart_dim_material` ;
- faits, calculés à la lecture depuis les tables métier :
  - `mart_site_production_day` (site de la mission × jour local de déchargement × matière) : rotations
    terminées, tonnage **pesé** seulement (pesées valides, en attente séparées, rotations sans pesée), jamais
    GPS ni capacité nominale (CLAUDE.md, RM-071/RM-072) ;
  - `mart_vehicle_fuel_day` (engin × site de la sortie × jour local de la demande) : sorties approuvées,
    rejetées, en attente ;
  - `mart_vehicle_maintenance_day` (engin × jour local de clôture d'OT) : OT clôturés, correctifs, durée de
    remise en service, main-d'œuvre, pièces valorisées ou non ;
  - `app.mart_vehicle_availability_day(from, to)` (engin × jour local) : durée de service, immobilisation
    (union des arrêts, sans double compte), pannes. Fonction et non vue : un fait journalier sans événement
    (jour de service sans OT) exige un calendrier borné, qu'une vue ne peut pas recevoir en paramètre.

Sécurité : vues `security_invoker = true` (la RLS forcée des tables lues s'applique au rôle **appelant**,
pas au propriétaire de la vue), filtre explicite `tenant_id = app.current_tenant_id()` en plus (aucune ligne
sans contexte société), `mf_app` en SELECT seulement ; fonction SECURITY INVOKER, période de 366 jours au plus.
Aucune vue matérialisée : PostgreSQL n'applique pas la RLS à une vue matérialisée (§5.3).

Chaque fait porte `rule_version` (provenance de la règle de calcul). Jour local = fuseau du site
(`site.timezone`, sinon `tenant.default_timezone`), comme les échéances (`organization.contracts.site_timezone`).

Revision ID: 0116
Revises: 0115
"""

from app.core.migration_tools import run_sql

revision = "0116"
down_revision = "0115"
branch_labels = None
depends_on = None

UPGRADE = r"""
-- Dimensions ------------------------------------------------------------------------------------------------
CREATE VIEW mart_dim_site WITH (security_invoker = true) AS
SELECT s.tenant_id, s.site_id, s.code, s.name, s.site_type, s.status,
       COALESCE(s.timezone, t.default_timezone) AS timezone
FROM site s
JOIN tenant t ON t.tenant_id = s.tenant_id
WHERE s.tenant_id = app.current_tenant_id();

CREATE VIEW mart_dim_vehicle WITH (security_invoker = true) AS
SELECT v.tenant_id, v.vehicle_id, v.site_id, ds.timezone, v.fleet_number, v.vehicle_category_id,
       c.code AS category_code, c.family AS category_family, v.ownership_type, v.subcontractor_id,
       v.status, v.commissioned_on, v.decommissioned_on, v.rated_payload_kg
FROM vehicle v
JOIN mart_dim_site ds ON ds.tenant_id = v.tenant_id AND ds.site_id = v.site_id
JOIN vehicle_category c ON c.tenant_id = v.tenant_id AND c.vehicle_category_id = v.vehicle_category_id
WHERE v.tenant_id = app.current_tenant_id();

CREATE VIEW mart_dim_material WITH (security_invoker = true) AS
SELECT m.tenant_id, m.material_id, m.code, m.name, m.is_waste, m.status
FROM material m
WHERE m.tenant_id = app.current_tenant_id();

-- Production pesée par site, jour local de déchargement et matière (dispatch.weighing.indicators) -----------
-- Pesée « vivante » : non annulée (au plus une par rotation, RM-090). Valide : pont-bascule, ou saisie
-- dégradée approuvée ; sinon en attente. Tonnage estimé (capacité nominale) volontairement absent.
CREATE VIEW mart_site_production_day WITH (security_invoker = true) AS
WITH live AS (
  SELECT t.tenant_id, t.rotation_id, t.net_kg, t.overload,
         (t.source = 'WEIGHBRIDGE' OR EXISTS (
            SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id
              AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'APPROVED')) AS valid
  FROM weighing_ticket t
  WHERE t.tenant_id = app.current_tenant_id()
    AND NOT EXISTS (
      SELECT 1 FROM weighing_ticket_decision d WHERE d.tenant_id = t.tenant_id
        AND d.weighing_ticket_id = t.weighing_ticket_id AND d.decision = 'VOIDED')
)
SELECT m.tenant_id, m.site_id, (r.unloaded_at AT TIME ZONE ds.timezone)::date AS day, m.material_id,
       count(*) AS rotations_completed,
       sum(extract(epoch FROM r.unloaded_at - r.loading_started_at)) AS cycle_seconds_total,
       count(*) FILTER (WHERE l.valid) AS measured_rotations,
       COALESCE(sum(l.net_kg) FILTER (WHERE l.valid), 0) AS measured_net_kg,
       count(*) FILTER (WHERE NOT l.valid) AS pending_rotations,
       COALESCE(sum(l.net_kg) FILTER (WHERE NOT l.valid), 0) AS pending_net_kg,
       count(*) FILTER (WHERE l.rotation_id IS NULL) AS unweighed_rotations,
       count(*) FILTER (WHERE l.overload) AS overload_tickets,
       'mart-production-1'::text AS rule_version
FROM rotation r
JOIN mission m ON m.tenant_id = r.tenant_id AND m.mission_id = r.mission_id
JOIN mart_dim_site ds ON ds.tenant_id = m.tenant_id AND ds.site_id = m.site_id
LEFT JOIN live l ON l.tenant_id = r.tenant_id AND l.rotation_id = r.rotation_id
WHERE r.tenant_id = app.current_tenant_id() AND r.status = 'COMPLETED'
GROUP BY m.tenant_id, m.site_id, (r.unloaded_at AT TIME ZONE ds.timezone)::date, m.material_id;

-- Carburant par engin, site de la sortie et jour local de la demande (costs.service, fuel.dashboard) --------
-- Une décision au plus par sortie (uq_fuel_issue_one_decision) ; l'approbation crée le mouvement de stock
-- ISSUE de même volume, daté de la demande.
CREATE VIEW mart_vehicle_fuel_day WITH (security_invoker = true) AS
SELECT i.tenant_id, i.vehicle_id, i.site_id, (i.requested_at AT TIME ZONE ds.timezone)::date AS day,
       count(*) AS issues_requested,
       count(*) FILTER (WHERE d.decision = 'APPROVED') AS approved_issues,
       COALESCE(sum(i.liters) FILTER (WHERE d.decision = 'APPROVED'), 0) AS approved_liters,
       count(*) FILTER (WHERE d.decision = 'APPROVED' AND i.full_tank) AS approved_full_tank_issues,
       count(*) FILTER (WHERE d.decision = 'REJECTED') AS rejected_issues,
       count(*) FILTER (WHERE d.decision IS NULL) AS pending_issues,
       COALESCE(sum(i.liters) FILTER (WHERE d.decision IS NULL), 0) AS pending_liters,
       'mart-fuel-1'::text AS rule_version
FROM fuel_issue i
JOIN mart_dim_site ds ON ds.tenant_id = i.tenant_id AND ds.site_id = i.site_id
LEFT JOIN fuel_issue_decision d ON d.tenant_id = i.tenant_id AND d.fuel_issue_id = i.fuel_issue_id
WHERE i.tenant_id = app.current_tenant_id()
GROUP BY i.tenant_id, i.vehicle_id, i.site_id, (i.requested_at AT TIME ZONE ds.timezone)::date;

-- Maintenance par engin et jour local de clôture d'OT (maintenance.reliability) -----------------------------
-- Fuseau du site actuel de l'engin (« le coût et la fiabilité suivent le site actuel », INDICATORS.md).
-- Main-d'œuvre et pièces : celles des OT clôturés ce jour (définition de la fiabilité ; le coût complet
-- date la main-d'œuvre au jour de saisie, voir §10). Coût pièces connu seulement en devise unique.
CREATE VIEW mart_vehicle_maintenance_day WITH (security_invoker = true) AS
WITH closed AS (
  SELECT wo.tenant_id, wo.work_order_id, wo.vehicle_id, dv.site_id, wo.kind,
         (wo.closed_at AT TIME ZONE dv.timezone)::date AS day,
         extract(epoch FROM wo.closed_at - wo.reported_at) AS repair_s
  FROM work_order wo
  JOIN mart_dim_vehicle dv ON dv.tenant_id = wo.tenant_id AND dv.vehicle_id = wo.vehicle_id
  WHERE wo.tenant_id = app.current_tenant_id() AND wo.closed_at IS NOT NULL
    AND wo.status NOT IN ('REJECTED', 'CANCELLED')
), labour AS (
  SELECT l.work_order_id, sum(l.minutes) AS minutes
  FROM work_order_labour l
  WHERE l.tenant_id = app.current_tenant_id()
  GROUP BY l.work_order_id
), parts AS (
  SELECT p.work_order_id, count(*) FILTER (WHERE p.total_cost IS NOT NULL) AS valued,
         count(*) FILTER (WHERE p.total_cost IS NULL) AS unvalued,
         sum(p.total_cost) AS known, array_agg(DISTINCT p.valuation_currency)
           FILTER (WHERE p.valuation_currency IS NOT NULL) AS currencies
  FROM spare_part_movement p
  WHERE p.tenant_id = app.current_tenant_id() AND p.movement_type = 'ISSUE' AND p.work_order_id IS NOT NULL
  GROUP BY p.work_order_id
), joined AS (
  SELECT c.*, COALESCE(lb.minutes, 0) AS labour_minutes, COALESCE(pt.valued, 0) AS valued,
         COALESCE(pt.unvalued, 0) AS unvalued, COALESCE(pt.known, 0) AS known, pt.currencies
  FROM closed c
  LEFT JOIN labour lb ON lb.work_order_id = c.work_order_id
  LEFT JOIN parts pt ON pt.work_order_id = c.work_order_id
), currencies AS (
  SELECT j.tenant_id, j.vehicle_id, j.day, count(DISTINCT cur) AS n, min(cur) AS currency
  FROM joined j LEFT JOIN LATERAL unnest(j.currencies) cur ON true
  GROUP BY j.tenant_id, j.vehicle_id, j.day
)
SELECT j.tenant_id, j.vehicle_id, j.site_id, j.day,
       count(*) AS work_orders_closed,
       count(*) FILTER (WHERE j.kind = 'CORRECTIVE') AS corrective_closed,
       COALESCE(sum(j.repair_s) FILTER (WHERE j.kind = 'CORRECTIVE'), 0) AS corrective_repair_seconds,
       sum(j.labour_minutes) AS labour_minutes,
       sum(j.valued) AS parts_issues_valued,
       sum(j.unvalued) AS parts_issues_unvalued,
       CASE WHEN max(cy.n) <= 1 THEN sum(j.known) END AS parts_cost_known,
       CASE WHEN max(cy.n) = 1 THEN max(cy.currency) END AS parts_currency,
       'mart-maintenance-1'::text AS rule_version
FROM joined j
JOIN currencies cy ON cy.tenant_id = j.tenant_id AND cy.vehicle_id = j.vehicle_id AND cy.day = j.day
GROUP BY j.tenant_id, j.vehicle_id, j.site_id, j.day;

-- Disponibilité par engin et jour local (maintenance.reliability) -------------------------------------------
-- Durée de service : jour ∩ [mise en service, réforme] ∩ [.., maintenant[ (dates locales du site actuel).
-- Immobilisation : union des intervalles [signalement (OT bloquant) ou début d'intervention, clôture ou
-- maintenant[ des OT hors REJECTED/CANCELLED, découpée sur la durée de service du jour.
-- Pannes : OT correctifs signalés dans le jour local.
CREATE FUNCTION app.mart_vehicle_availability_day(p_from date, p_to date)
RETURNS TABLE (
  tenant_id uuid, vehicle_id uuid, site_id uuid, day date,
  service_seconds numeric, downtime_seconds numeric, failures bigint, rule_version text
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
#variable_conflict use_column
DECLARE
  v_tenant uuid := app.current_tenant_id();
  v_now timestamptz := now();
BEGIN
  IF p_from IS NULL OR p_to IS NULL OR p_to < p_from OR p_to - p_from > 365 THEN
    RAISE EXCEPTION 'période de disponibilité invalide (366 jours au plus)' USING ERRCODE = '22023';
  END IF;
  IF v_tenant IS NULL THEN
    RETURN;
  END IF;
  RETURN QUERY
  WITH days AS (
    SELECT dv.tenant_id, dv.vehicle_id, dv.site_id, dv.timezone, g::date AS day,
           g::date::timestamp AT TIME ZONE dv.timezone AS day_start,
           greatest(least((g::date + 1)::timestamp AT TIME ZONE dv.timezone, v_now),
                    g::date::timestamp AT TIME ZONE dv.timezone) AS day_end,
           CASE WHEN dv.commissioned_on IS NULL THEN '-infinity'::timestamptz
                ELSE dv.commissioned_on::timestamp AT TIME ZONE dv.timezone END AS in_service,
           CASE WHEN dv.decommissioned_on IS NULL THEN 'infinity'::timestamptz
                ELSE (dv.decommissioned_on + 1)::timestamp AT TIME ZONE dv.timezone END AS out_of_service
    FROM mart_dim_vehicle dv
    CROSS JOIN generate_series(p_from::timestamp, p_to::timestamp, interval '1 day') g
    WHERE dv.tenant_id = v_tenant
  ), windows AS (
    SELECT d.*, greatest(d.day_start, d.in_service) AS s, least(d.day_end, d.out_of_service) AS e
    FROM days d
    WHERE d.day_start < v_now
  ), stops AS (
    SELECT wo.vehicle_id, range_agg(tstzrange(b.begin_at, COALESCE(wo.closed_at, v_now))) AS down
    FROM work_order wo
    CROSS JOIN LATERAL (
      SELECT CASE WHEN wo.immobilize THEN wo.reported_at ELSE wo.started_at END AS begin_at) b
    WHERE wo.tenant_id = v_tenant AND wo.status NOT IN ('REJECTED', 'CANCELLED')
      AND b.begin_at IS NOT NULL AND b.begin_at < COALESCE(wo.closed_at, v_now)
      AND b.begin_at < (p_to + 2)::timestamp AT TIME ZONE 'UTC'
      AND (wo.closed_at IS NULL OR wo.closed_at > (p_from - 2)::timestamp AT TIME ZONE 'UTC')
    GROUP BY wo.vehicle_id
  ), failures AS (
    SELECT w.vehicle_id, w.day, count(*) AS n
    FROM windows w
    JOIN work_order wo ON wo.tenant_id = w.tenant_id AND wo.vehicle_id = w.vehicle_id
    WHERE wo.tenant_id = v_tenant AND wo.kind = 'CORRECTIVE' AND wo.status NOT IN ('REJECTED', 'CANCELLED')
      AND wo.reported_at >= w.day_start AND wo.reported_at < w.day_end
    GROUP BY w.vehicle_id, w.day
  )
  SELECT w.tenant_id, w.vehicle_id, w.site_id, w.day,
         CASE WHEN w.s < w.e THEN extract(epoch FROM w.e - w.s) ELSE 0 END,
         CASE WHEN w.s < w.e AND st.down IS NOT NULL THEN COALESCE((
           SELECT sum(extract(epoch FROM upper(r) - lower(r)))
           FROM unnest(st.down * tstzmultirange(tstzrange(w.s, w.e))) r), 0) ELSE 0 END,
         COALESCE(f.n, 0),
         'mart-availability-1'::text
  FROM windows w
  LEFT JOIN stops st ON st.vehicle_id = w.vehicle_id
  LEFT JOIN failures f ON f.vehicle_id = w.vehicle_id AND f.day = w.day
  ORDER BY w.day, w.vehicle_id;
END $$;

DO $$
DECLARE v text;
BEGIN
  FOREACH v IN ARRAY ARRAY['mart_dim_site', 'mart_dim_vehicle', 'mart_dim_material', 'mart_site_production_day',
                           'mart_vehicle_fuel_day', 'mart_vehicle_maintenance_day'] LOOP
    EXECUTE format('REVOKE ALL ON %I FROM PUBLIC', v);
    EXECUTE format('GRANT SELECT ON %I TO mf_app', v);
  END LOOP;
END $$;
REVOKE ALL ON FUNCTION app.mart_vehicle_availability_day(date, date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mart_vehicle_availability_day(date, date) TO mf_app;
"""

# Aucune donnée : vues et fonction seulement, recalculables (pas de garde destructive).
DOWNGRADE = r"""
DROP FUNCTION app.mart_vehicle_availability_day(date, date);
DROP VIEW mart_vehicle_maintenance_day;
DROP VIEW mart_vehicle_fuel_day;
DROP VIEW mart_site_production_day;
DROP VIEW mart_dim_material;
DROP VIEW mart_dim_vehicle;
DROP VIEW mart_dim_site;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
