-- Empreinte de contenu par table (lecture seule) : « table|lignes|somme de hachages 64 bits ».
-- Indépendante de l'ordre physique ; aucune donnée métier n'est affichée.
-- Source et copie doivent être lues au même état : base au repos, ou instantané de pg_dump.
-- Exécution : psql -XqAt -v ON_ERROR_STOP=1 -f database-fingerprint.sql, en super-utilisateur
-- (sous un rôle soumis à la RLS, l'empreinte serait celle d'une base vide).
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ;
SET LOCAL timezone = 'UTC';
SET LOCAL datestyle = 'ISO, YMD';
SET LOCAL intervalstyle = 'postgres';
SET LOCAL extra_float_digits = 1;
SET LOCAL bytea_output = 'hex';
SET LOCAL search_path = public;
CREATE TEMP TABLE fingerprint (line text) ON COMMIT DROP;
DO $body$
DECLARE
  relation regclass;
  line text;
BEGIN
  IF NOT (SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user) THEN
    RAISE EXCEPTION 'empreinte refusée : le rôle courant est soumis à la RLS';
  END IF;
  FOR relation IN
    SELECT c.oid::regclass FROM pg_class c
    WHERE c.relnamespace = 'public'::regnamespace AND c.relkind = 'r'
      -- Tables des extensions (spatial_ref_sys) : fournies par l'image, hors sauvegarde.
      AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
    ORDER BY c.relname
  LOOP
    EXECUTE format(
      'SELECT %L || ''|'' || count(*) || ''|'' || coalesce(sum(hashtextextended(t::text, 0)::numeric), 0) FROM %s t',
      relation::text, relation
    ) INTO line;
    INSERT INTO fingerprint VALUES (line);
  END LOOP;
END
$body$;
SELECT line FROM fingerprint ORDER BY line COLLATE "C";
ROLLBACK;
