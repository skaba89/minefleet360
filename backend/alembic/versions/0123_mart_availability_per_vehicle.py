"""Disponibilité filtrée sur UN engin dans la fonction (P14-04) : mêmes lignes, même règle.

Mesure `bench-marts` du 30-12 : la disponibilité d'un engin sur 366 jours (101 ms au p95) coûtait presque
autant que celle de toute la flotte (111 ms). La fonction de 0116 calcule tous les engins × tous les jours ;
l'API filtrait l'engin APRÈS (une fonction plpgsql est opaque au planificateur).

- Nouvelle forme `app.mart_vehicle_availability_day(p_from, p_to, p_vehicle uuid)` : corps de 0116 à
  l'identique, plus `p_vehicle IS NULL OR vehicle_id = p_vehicle` sur les engins (jours générés) et sur les
  OT d'immobilisation. Les pannes se joignent aux jours déjà filtrés. `NULL` = toute la flotte.
- La forme à deux paramètres reste (le code déjà installé l'appelle, y compris la cible de retour arrière)
  et délègue à la nouvelle avec `NULL` : une seule définition de la règle `mart-availability-1`.
- Même sécurité : `SECURITY INVOKER`, `search_path` figé, aucune exécution pour PUBLIC, `mf_app` seul.

Équivalence testée : pour chaque engin, la nouvelle forme rend exactement les lignes de la forme complète
filtrée sur cet engin (`test_data_marts.py`). Retour : la forme à trois paramètres est supprimée et le corps
de 0116 remis tel quel dans la forme à deux paramètres.

Revision ID: 0123
Revises: 0122
"""

from app.core.migration_tools import run_sql

revision = "0123"
down_revision = "0122"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE FUNCTION app.mart_vehicle_availability_day(p_from date, p_to date, p_vehicle uuid)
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
    WHERE dv.tenant_id = v_tenant AND (p_vehicle IS NULL OR dv.vehicle_id = p_vehicle)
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
      AND (p_vehicle IS NULL OR wo.vehicle_id = p_vehicle)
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

REVOKE ALL ON FUNCTION app.mart_vehicle_availability_day(date, date, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION app.mart_vehicle_availability_day(date, date, uuid) TO mf_app;

CREATE OR REPLACE FUNCTION app.mart_vehicle_availability_day(p_from date, p_to date)
RETURNS TABLE (
  tenant_id uuid, vehicle_id uuid, site_id uuid, day date,
  service_seconds numeric, downtime_seconds numeric, failures bigint, rule_version text
)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path = pg_catalog, public
AS $$
  SELECT * FROM app.mart_vehicle_availability_day(p_from, p_to, NULL::uuid) f ORDER BY f.day, f.vehicle_id
$$;
"""

DOWNGRADE = r"""
CREATE OR REPLACE FUNCTION app.mart_vehicle_availability_day(p_from date, p_to date)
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

DROP FUNCTION app.mart_vehicle_availability_day(date, date, uuid);
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
