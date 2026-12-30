"""Fait maintenance (0116) réécrit SANS auto-jointure : mêmes lignes, même règle `mart-maintenance-1`.

Mesure P14-04 du 30-12 (workflow `bench-marts`, run 52701203110) : la lecture filtrée sur UN site prenait
106 ms contre 11 ms pour toute la société. Cause lue dans le plan : la vue de 0116 joignait le CTE `joined`
à son propre agrégat par devise (`currencies`). Référencé deux fois, le CTE est MATÉRIALISÉ sur tout
l'historique (aucun filtre de période ou de site ne descend), puis relu une fois par ligne quand le
planificateur sous-estime le filtre (1 ligne prévue, 1 350 réelles) : coût quadratique en nombre d'OT
clôturés.

Réécriture : une seule passe. Les devises de chaque OT sont dépliées (`unnest … WITH ORDINALITY`) ; seule la
première ligne d'un OT (`head`) entre dans les comptes et les sommes, si bien que chaque OT pèse une fois,
et `count(DISTINCT cur)` / `min(cur)` remplacent l'agrégat `currencies` sur le même groupe. Le site du
groupe est le site ACTUEL de l'engin (`mart_dim_vehicle`), fonction de l'engin : les groupes (engin, jour)
de l'ancien agrégat et (engin, site, jour) du résultat sont donc les mêmes. Colonnes, types et ordre
inchangés (`CREATE OR REPLACE VIEW` : droits et `security_invoker` conservés). Le CTE n'étant plus
référencé qu'une fois, PostgreSQL l'intègre à la requête et les filtres de jour et de site descendent.

Équivalence vérifiée par test sur des OT à une, deux et zéro devise (`test_data_marts.py`), contre le texte
de l'ancienne vue. Aucune table, aucune donnée modifiée ; retour : la définition de 0116 est remise telle
quelle.

Revision ID: 0122
Revises: 0121
"""

from app.core.migration_tools import run_sql

revision = "0122"
down_revision = "0121"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE OR REPLACE VIEW mart_vehicle_maintenance_day WITH (security_invoker = true) AS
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
), expanded AS (
  -- Une ligne par OT et devise distincte de ses sorties (une seule si aucune devise) ; `head` marque la
  -- première, seule comptée dans les sommes : chaque OT pèse exactement une fois.
  SELECT c.*, COALESCE(lb.minutes, 0) AS labour_minutes, COALESCE(pt.valued, 0) AS valued,
         COALESCE(pt.unvalued, 0) AS unvalued, COALESCE(pt.known, 0) AS known,
         u.cur, (u.k IS NULL OR u.k = 1) AS head
  FROM closed c
  LEFT JOIN labour lb ON lb.work_order_id = c.work_order_id
  LEFT JOIN parts pt ON pt.work_order_id = c.work_order_id
  LEFT JOIN LATERAL unnest(pt.currencies) WITH ORDINALITY u(cur, k) ON true
)
SELECT e.tenant_id, e.vehicle_id, e.site_id, e.day,
       count(*) FILTER (WHERE e.head) AS work_orders_closed,
       count(*) FILTER (WHERE e.head AND e.kind = 'CORRECTIVE') AS corrective_closed,
       COALESCE(sum(e.repair_s) FILTER (WHERE e.head AND e.kind = 'CORRECTIVE'), 0) AS corrective_repair_seconds,
       sum(e.labour_minutes) FILTER (WHERE e.head) AS labour_minutes,
       sum(e.valued) FILTER (WHERE e.head) AS parts_issues_valued,
       sum(e.unvalued) FILTER (WHERE e.head) AS parts_issues_unvalued,
       CASE WHEN count(DISTINCT e.cur) <= 1 THEN sum(e.known) FILTER (WHERE e.head) END AS parts_cost_known,
       CASE WHEN count(DISTINCT e.cur) = 1 THEN min(e.cur) END AS parts_currency,
       'mart-maintenance-1'::text AS rule_version
FROM expanded e
GROUP BY e.tenant_id, e.vehicle_id, e.site_id, e.day;
"""

DOWNGRADE = r"""
CREATE OR REPLACE VIEW mart_vehicle_maintenance_day WITH (security_invoker = true) AS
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
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
