-- FINAL99 P02-C : volume IoT synthétique reproductible et plans des lectures Smart Wheel.
-- À exécuter en super-utilisateur sur une base JETABLE *_test migrée. Aucune donnée réelle.
-- 1 site, 240 capteurs (40 engins à 6 roues), 31 jours, une mesure toutes les 10 minutes.
\set ON_ERROR_STOP on
\timing on
SELECT current_database() ~ '^minefleet_[a-z0-9]+_test$' AS jetable \gset
\if :jetable
\else
  \echo 'Base non jetable : arrêt.'
  \quit
\endif
\set t '''00000000-0000-4000-8000-00000000b000'''
\set s '''00000000-0000-4000-8000-00000000b001'''
SET session_replication_role = replica; -- chargement massif : clés étrangères et triggers non évalués
INSERT INTO iot_sensor (sensor_id, tenant_id, site_id, gateway_id, manufacturer_id, external_id, model, source_kind, sensor_kind)
SELECT ('00000000-0000-4000-8001-' || lpad(n::text, 12, '0'))::uuid, :t, :s, :s, :s, 'bench-' || n, 'Fictif', 'PHYSICAL', 'TPMS'
FROM generate_series(1, 240) n;
INSERT INTO iot_wheel_measurement (tenant_id, sensor_id, site_id, source_kind, sensor_kind, external_event_id, digest, measured_at, received_at, pressure_kpa, temperature_c)
SELECT :t, ('00000000-0000-4000-8001-' || lpad(n::text, 12, '0'))::uuid, :s, 'PHYSICAL', 'TPMS', i::text, repeat('a', 64),
       at, at + interval '2 s', 700 + (hashint4(i * 1000 + n) % 100), 40
FROM generate_series(0, 4463) i, generate_series(1, 240) n, LATERAL (SELECT timestamptz '2026-11-01' + i * interval '10 min' AS at) x;
-- 5 % de mesures à revoir, dont 1 % décidées.
INSERT INTO iot_wheel_review_event (tenant_id, site_id, measurement_id, review_code, evaluated_at)
SELECT tenant_id, site_id, measurement_id, 'LOW_PRESSURE', received_at FROM iot_wheel_measurement
WHERE tenant_id = :t AND hashtextextended(measurement_id::text, 0) % 20 = 0;
INSERT INTO iot_wheel_review_decision (tenant_id, site_id, measurement_id, review_code, action, note, actor_user_id, recorded_at)
SELECT tenant_id, site_id, measurement_id, review_code, 'QUALIFIED', 'Synthétique', :s, evaluated_at FROM iot_wheel_review_event
WHERE tenant_id = :t AND hashtextextended(measurement_id::text, 1) % 5 = 0;
SET session_replication_role = origin;
VACUUM ANALYZE iot_sensor; VACUUM ANALYZE iot_wheel_measurement; VACUUM ANALYZE iot_wheel_review_event; VACUUM ANALYZE iot_wheel_review_decision;
SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) FROM pg_stat_user_tables WHERE relname LIKE 'iot_wheel%' AND n_live_tup > 0;
