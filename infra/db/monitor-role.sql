-- Activation du rôle de supervision mf_monitor (P11-23). À exécuter par le SUPER-UTILISATEUR de l'instance,
-- sur la base applicative, UNIQUEMENT sur décision du propriétaire (docs/ops/OBSERVABILITE_SONDES.md §4).
-- Idempotent. Exige la migration 0118 (schéma monitor) et la variable psql `monitor_pw`, transmise par
-- l'entrée standard (jamais en argument de commande, jamais dans le dépôt) :
--
--   { printf '\\set monitor_pw %s\n' "$(cat /etc/minefleet/observability-db.secret)"; \
--     cat infra/db/monitor-role.sql; } | docker exec -i minefleet-db-1 psql -XqAt -U postgres -d minefleet
--
-- Droits obtenus : connexion à cette base, USAGE sur le schéma monitor, EXECUTE sur monitor.snapshot().
-- Aucun droit sur une table ou une vue, ni super-utilisateur, ni BYPASSRLS, ni CREATEROLE ; transactions en
-- lecture seule par défaut ; deux connexions au plus.
\set ON_ERROR_STOP 1
\if :{?monitor_pw}
\else
  \echo 'ÉCHEC : variable monitor_pw absente'
  \quit 3
\endif

SELECT to_regprocedure('monitor.snapshot()') IS NOT NULL AS has_snapshot,
       NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'mf_monitor') AS create_role,
       current_database() AS dbname
\gset
\if :has_snapshot
\else
  \echo 'ÉCHEC : monitor.snapshot() absente (migration 0118 requise)'
  \quit 3
\endif

BEGIN;
-- Le mot de passe ne doit apparaître dans aucun journal du serveur.
SET LOCAL log_statement = 'none';
SET LOCAL log_min_duration_statement = -1;
SET LOCAL log_min_error_statement = 'panic';
\if :create_role
CREATE ROLE mf_monitor NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT;
\endif
ALTER ROLE mf_monitor LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS NOINHERIT NOREPLICATION
  CONNECTION LIMIT 2 PASSWORD :'monitor_pw';
ALTER ROLE mf_monitor SET timezone = 'UTC';
ALTER ROLE mf_monitor SET default_transaction_read_only = on;
ALTER ROLE mf_monitor SET statement_timeout = '20s';
GRANT CONNECT ON DATABASE :"dbname" TO mf_monitor;
GRANT USAGE ON SCHEMA monitor TO mf_monitor;
GRANT EXECUTE ON FUNCTION monitor.snapshot() TO mf_monitor;
COMMIT;
\unset monitor_pw

-- Contrôle : attributs et droits exacts (une ligne « OK »).
SELECT CASE WHEN r.rolcanlogin AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolcreaterole OR r.rolcreatedb
                                         OR r.rolreplication)
             AND has_function_privilege('mf_monitor', 'monitor.snapshot()', 'EXECUTE')
             AND NOT has_function_privilege('mf_app', 'monitor.snapshot()', 'EXECUTE')
             AND NOT EXISTS (
               SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname IN ('public', 'app', 'monitor') AND c.relkind IN ('r', 'p', 'v', 'm')
                  AND has_table_privilege('mf_monitor', c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE'))
            THEN 'OK : mf_monitor activé' ELSE 'ÉCHEC : droits inattendus' END
  FROM pg_roles r WHERE r.rolname = 'mf_monitor';
