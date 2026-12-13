-- FINAL99 P03 : volume synthétique reproductible pour la Tour de contrôle. Aucune donnée réelle.
-- En super-utilisateur, sur une base JETABLE *_test migrée et vide.
-- 1 société, 10 sites, 500 engins ; 100 000 alertes GPS, 50 000 OT, 100 000 mesures de roue,
-- 200 000 positions ; 23 010 signaux ouverts, dont 20 000 revues de roue jamais résolues.
\set ON_ERROR_STOP on
SELECT current_database() ~ '^minefleet_[a-z0-9]+_test$' AS jetable \gset
\if :jetable
\else
  \echo 'Base non jetable : arrêt.'
  \quit
\endif
BEGIN;
SET LOCAL session_replication_role = replica; -- chargement massif : clés étrangères et triggers non évalués
CREATE TEMP TABLE k ON COMMIT DROP AS SELECT '00000000-0000-4000-8000-00000000c000'::uuid AS t,
  timestamptz '2026-12-13 12:00+00' AS fin;
CREATE FUNCTION pg_temp.id(kind int, n bigint) RETURNS uuid LANGUAGE sql IMMUTABLE AS
  $$ SELECT ('00000000-0000-4000-' || (8000 + kind) || '-' || lpad(n::text, 12, '0'))::uuid $$;
INSERT INTO tenant (tenant_id, code, legal_name, display_name) SELECT t, 'bench-tour', 'Banc fictif', 'Banc fictif' FROM k;
INSERT INTO site (site_id, tenant_id, code, name, site_type)
  SELECT pg_temp.id(1, n), t, 'BENCH-' || n, 'Site fictif ' || n, 'MINE' FROM k, generate_series(0, 9) n;
INSERT INTO vehicle (vehicle_id, tenant_id, site_id, vehicle_category_id, fleet_number)
  SELECT pg_temp.id(2, n), t, pg_temp.id(1, n % 10), t, 'B-' || n FROM k, generate_series(0, 499) n;
INSERT INTO gps_alert (tenant_id, site_id, vehicle_id, kind, opened_at, last_measured_at, closed_at, latitude, longitude,
                       speed_limit_kmh, peak_speed_kmh, acknowledged_at, acknowledged_by)
  SELECT t, pg_temp.id(1, n % 10), pg_temp.id(2, n % 500), 'OVERSPEED', at, at, at, 10, -12, 40, 55,
         CASE WHEN n >= 2000 THEN at END, CASE WHEN n >= 2000 THEN t END
  FROM k, generate_series(0, 99999) n, LATERAL (SELECT fin - n * interval '2 min' AS at) x;
INSERT INTO work_order (tenant_id, number, site_id, vehicle_id, priority, symptom_code, status, assigned_to,
                        reported_at, reported_by, closed_at, closed_by)
  SELECT t, n + 1, pg_temp.id(1, n % 10), pg_temp.id(2, n % 500), CASE WHEN n % 20 = 0 THEN 'CRITICAL' ELSE 'NORMAL' END,
         'ENGINE', CASE WHEN n < 1000 THEN 'REQUESTED' ELSE 'CLOSED' END, CASE WHEN n >= 1000 THEN t END, at, t,
         CASE WHEN n >= 1000 THEN at END, CASE WHEN n >= 1000 THEN t END
  FROM k, generate_series(0, 49999) n, LATERAL (SELECT fin - n * interval '5 min' AS at) x;
INSERT INTO hse_incident (tenant_id, site_id, number, category, severity, title, description, occurred_at, reported_at, reported_by)
  SELECT t, pg_temp.id(1, n), n + 1, 'NEAR_MISS', 'HIGH', 'Événement fictif', 'Description fictive', fin, fin, t
  FROM k, generate_series(0, 9) n;
INSERT INTO iot_sensor (sensor_id, tenant_id, site_id, gateway_id, manufacturer_id, external_id, model, source_kind, sensor_kind)
  SELECT pg_temp.id(3, n), t, pg_temp.id(1, n % 10), t, t, 'bench-' || n, 'Fictif', 'PHYSICAL', 'TPMS' FROM k, generate_series(0, 499) n;
INSERT INTO iot_wheel_binding (tenant_id, site_id, sensor_id, vehicle_id, position_code, valid_from)
  SELECT t, pg_temp.id(1, n % 10), pg_temp.id(3, n), pg_temp.id(2, n), 'FL', fin - interval '2 years' FROM k, generate_series(0, 499) n;
INSERT INTO iot_wheel_measurement (measurement_id, tenant_id, sensor_id, site_id, source_kind, sensor_kind, external_event_id,
                                   digest, measured_at, received_at, pressure_kpa, temperature_c)
  SELECT pg_temp.id(4, n), t, pg_temp.id(3, n % 500), pg_temp.id(1, n % 10), 'PHYSICAL', 'TPMS', n::text, repeat('b', 64),
         at, at + interval '2 s', 500, 40
  FROM k, generate_series(0, 99999) n, LATERAL (SELECT fin - n * interval '1 min' AS at) x;
INSERT INTO iot_wheel_review_event (tenant_id, site_id, measurement_id, review_code, evaluated_at)
  SELECT m.tenant_id, m.site_id, m.measurement_id, 'LOW_PRESSURE', m.received_at
  FROM iot_wheel_measurement m, k WHERE m.tenant_id = t AND m.external_event_id::int % 5 = 0;
-- Un cinquième des revues est qualifié ; aucune n'est résolue.
INSERT INTO iot_wheel_review_decision (tenant_id, site_id, measurement_id, review_code, action, note, actor_user_id, recorded_at)
  SELECT e.tenant_id, e.site_id, e.measurement_id, e.review_code, 'QUALIFIED', 'Fictif', t, e.evaluated_at
  FROM iot_wheel_review_event e, k WHERE e.tenant_id = t AND hashtextextended(e.measurement_id::text, 1) % 5 = 0;
INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, longitude, recorded_at, received_at)
  SELECT t, pg_temp.id(2, n % 500), pg_temp.id(1, n % 10), 'B' || n % 500, 10, -12, at, at
  FROM k, generate_series(0, 199999) n, LATERAL (SELECT fin - n * interval '10 s' AS at) x;
COMMIT;
VACUUM ANALYZE;
SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE n_live_tup > 0 AND schemaname = 'public' ORDER BY 2 DESC LIMIT 9;
