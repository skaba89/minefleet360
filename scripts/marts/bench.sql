-- FINAL99 P14-04 : volume SYNTHÉTIQUE des faits analytiques (moins de 100 000 lignes, deux sociétés fictives).
-- Base *_test JETABLE seulement, migrée et vide, sous le compte administrateur de la base (déclencheurs et clés
-- étrangères suspendus pendant le chargement) :
--   psql -v ON_ERROR_STOP=1 -1 -d minefleet_<lot>_test -f scripts/marts/bench.sql
DO $$ BEGIN
  IF current_database() !~ '_test$' THEN RAISE EXCEPTION 'Base *_test exigée'; END IF;
END $$;
SET LOCAL session_replication_role = replica;
SET LOCAL timezone = 'UTC';

CREATE FUNCTION pg_temp.u(k text) RETURNS uuid LANGUAGE sql IMMUTABLE AS $$ SELECT md5(k)::uuid $$;
-- Société A (mesurée) et société B (voisine, pour que la RLS ait quelque chose à écarter).
CREATE TEMP TABLE p (t text, tid uuid, vehicles int, missions int, fuels int, orders int);
INSERT INTO p VALUES ('a', '00000000-0000-4000-8000-00000000a404', 50, 3900, 5000, 1350),
                     ('b', '00000000-0000-4000-8000-00000000b404', 10, 450, 500, 150);

INSERT INTO tenant (tenant_id, code, legal_name, display_name)
  SELECT tid, 'bench-p1404-' || t, 'Société fictive ' || t, 'Fictive ' || t FROM p;
INSERT INTO site (tenant_id, site_id, code, name, site_type, timezone)
  SELECT tid, pg_temp.u(t || 'site' || s), 'S' || s, 'Site fictif ' || s, 'MINE',
         (ARRAY['Africa/Conakry', 'Africa/Lagos', NULL])[s + 1]
  FROM p, generate_series(0, 2) s;
INSERT INTO vehicle_category (tenant_id, vehicle_category_id, code, family, label_fr)
  SELECT tid, pg_temp.u(t || 'cat'), 'BENCH_TRUCK', 'HAULAGE', 'Tombereau fictif' FROM p;
INSERT INTO vehicle (tenant_id, vehicle_id, site_id, vehicle_category_id, fleet_number)
  SELECT tid, pg_temp.u(t || 'veh' || v), pg_temp.u(t || 'site' || v % 3), pg_temp.u(t || 'cat'), 'ENG-' || v
  FROM p, generate_series(0, vehicles - 1) v;
INSERT INTO material (tenant_id, material_id, code, name)
  SELECT tid, pg_temp.u(t || 'mat' || m), 'MAT-' || m, 'Matière fictive ' || m FROM p, generate_series(0, 2) m;
INSERT INTO site_location (tenant_id, site_id, site_location_id, code, name, kind)
  SELECT tid, pg_temp.u(t || 'site' || s), pg_temp.u(t || k || s), k || '-' || s, k || ' ' || s, k
  FROM p, generate_series(0, 2) s, unnest(ARRAY['LOADING_POINT', 'DUMP_POINT', 'WEIGHBRIDGE']) k;

-- Missions réparties sur les 365 jours avant le 2026-12-24 ; 10 rotations terminées par mission.
INSERT INTO mission (tenant_id, mission_id, site_id, vehicle_assignment_id, vehicle_id, driver_id,
                     origin_location_id, destination_location_id, material_id, planned_start, status, created_by)
  SELECT tid, pg_temp.u(t || 'mis' || i), pg_temp.u(t || 'site' || v % 3), pg_temp.u(t || 'asg' || v),
         pg_temp.u(t || 'veh' || v), pg_temp.u(t || 'drv' || v), pg_temp.u(t || 'LOADING_POINT' || v % 3),
         pg_temp.u(t || 'DUMP_POINT' || v % 3), pg_temp.u(t || 'mat' || i % 3),
         '2025-12-24T00:00:00Z'::timestamptz + (i / vehicles) * (interval '365 days' / (missions / vehicles)),
         'COMPLETED', pg_temp.u(t || 'usr')
  FROM p, generate_series(0, missions - 1) i, LATERAL (SELECT i % vehicles AS v) x;
INSERT INTO rotation (tenant_id, rotation_id, mission_id, sequence, vehicle_id, driver_id, loading_started_at,
                      loaded_at, unloading_started_at, unloaded_at, status)
  SELECT m.tenant_id, pg_temp.u(m.mission_id::text || r), m.mission_id, r, m.vehicle_id, m.driver_id, s,
         s + interval '8 minutes', s + interval '25 minutes' + j * interval '1 minute',
         s + interval '30 minutes' + j * interval '1 minute', 'COMPLETED'
  FROM mission m, generate_series(1, 10) r,
       LATERAL (SELECT abs(hashtext(m.mission_id::text || r)) % 40 AS j) y,
       LATERAL (SELECT m.planned_start + r * interval '10 hours' + j * interval '1 minute' AS s) z
  WHERE m.tenant_id IN (SELECT tid FROM p);
-- 80 % des rotations pesées, dont 5 % en saisie dégradée (9 sur 10 approuvées) et 1 % annulées.
INSERT INTO weighing_ticket (tenant_id, weighing_ticket_id, site_id, mission_id, rotation_id, vehicle_id,
                             weighbridge_location_id, ticket_number, source, degraded_reason, weighed_at,
                             gross_kg, tare_kg, recorded_by, recorded_at)
  SELECT r.tenant_id, pg_temp.u('wt' || r.rotation_id), m.site_id, m.mission_id, r.rotation_id, r.vehicle_id,
         pg_temp.u('wb' || m.site_id), left(md5(r.rotation_id::text), 20),
         CASE WHEN d THEN 'MANUAL_DEGRADED' ELSE 'WEIGHBRIDGE' END, CASE WHEN d THEN 'WEIGHBRIDGE_DOWN' END,
         r.loaded_at, 50000 + h % 9000, 18000, pg_temp.u('usr'), r.unloaded_at
  FROM rotation r JOIN mission m USING (tenant_id, mission_id),
       LATERAL (SELECT abs(hashtext('p' || r.rotation_id)) AS h) x, LATERAL (SELECT h % 100 < 5 AS d) y
  WHERE r.sequence <= 8 AND r.tenant_id IN (SELECT tid FROM p);
INSERT INTO weighing_ticket_decision (tenant_id, weighing_ticket_id, decision, reason, decided_by, decided_at)
  SELECT tenant_id, weighing_ticket_id, CASE WHEN h = 99 THEN 'VOIDED' ELSE 'APPROVED' END,
         CASE WHEN h = 99 THEN 'ENTRY_ERROR' END, pg_temp.u('usr'), recorded_at + interval '1 hour'
  FROM weighing_ticket, LATERAL (SELECT abs(hashtext('d' || weighing_ticket_id)) % 100 AS h) x
  WHERE tenant_id IN (SELECT tid FROM p) AND (h = 99 OR (source = 'MANUAL_DEGRADED' AND h < 90));

INSERT INTO fuel_issue (tenant_id, fuel_issue_id, site_id, fuel_tank_id, vehicle_id, driver_id, liters,
                        full_tank, requested_at, requested_by, recorded_at)
  SELECT tid, pg_temp.u(t || 'fuel' || i), pg_temp.u(t || 'site' || v % 3), pg_temp.u(t || 'tank' || v % 3),
         pg_temp.u(t || 'veh' || v), pg_temp.u(t || 'drv' || v), 80 + (i * 37 % 4000) / 10.0, i % 2 = 0, at,
         pg_temp.u(t || 'usr'), at
  FROM p, generate_series(0, fuels - 1) i, LATERAL (SELECT i % vehicles AS v) x,
       LATERAL (SELECT '2025-12-24T06:00:00Z'::timestamptz + i * (interval '365 days' / fuels) AS at) y;
INSERT INTO fuel_issue_decision (tenant_id, fuel_issue_id, decision, reason_code, decided_by, decided_at)
  SELECT tenant_id, fuel_issue_id, CASE WHEN h < 5 THEN 'REJECTED' ELSE 'APPROVED' END,
         CASE WHEN h < 5 THEN 'OTHER' END, pg_temp.u('usr'), recorded_at + interval '10 minutes'
  FROM fuel_issue, LATERAL (SELECT abs(hashtext(fuel_issue_id::text)) % 100 AS h) x
  WHERE tenant_id IN (SELECT tid FROM p) AND h < 98;

INSERT INTO work_order (tenant_id, work_order_id, number, site_id, vehicle_id, kind, priority, symptom_code,
                        immobilize, status, assigned_to, reported_at, reported_by, started_at, closed_at, closed_by)
  SELECT tid, pg_temp.u(t || 'wo' || i), i + 1, pg_temp.u(t || 'site' || v % 3), pg_temp.u(t || 'veh' || v),
         CASE WHEN i % 3 = 0 THEN 'PREVENTIVE' ELSE 'CORRECTIVE' END, 'NORMAL', 'ENGINE', i % 4 = 1, 'CLOSED',
         pg_temp.u(t || 'mec'), at, pg_temp.u(t || 'usr'), at + interval '2 hours',
         at + (4 + i % 60) * interval '1 hour', pg_temp.u(t || 'usr')
  FROM p, generate_series(0, orders - 1) i, LATERAL (SELECT i % vehicles AS v) x,
       LATERAL (SELECT '2025-12-24T03:00:00Z'::timestamptz + i * (interval '360 days' / orders) AS at) y;
INSERT INTO work_order_labour (tenant_id, work_order_id, mechanic_id, minutes, performed_on, recorded_by, recorded_at)
  SELECT tenant_id, work_order_id, assigned_to, 30 + number % 400, closed_at::date, assigned_to, closed_at
  FROM work_order WHERE tenant_id IN (SELECT tid FROM p);
-- Une sortie de pièces pour un OT sur deux, dont une sur dix non valorisée.
INSERT INTO spare_part_movement (tenant_id, site_id, spare_part_store_id, spare_part_id, work_order_id,
                                 spare_part_reservation_id, movement_type, quantity, reference, unit_cost,
                                 total_cost, valuation_currency, recorded_by, recorded_at)
  SELECT tenant_id, site_id, pg_temp.u('st' || site_id), pg_temp.u('part' || number % 20), work_order_id,
         pg_temp.u('res' || work_order_id), 'ISSUE', 2, 'B-' || work_order_id,
         CASE WHEN number % 20 <> 0 THEN 1500 END, CASE WHEN number % 20 <> 0 THEN 3000 END,
         CASE WHEN number % 20 <> 0 THEN 'GNF' END, assigned_to, closed_at
  FROM work_order WHERE tenant_id IN (SELECT tid FROM p) AND number % 2 = 0;

ANALYZE;
