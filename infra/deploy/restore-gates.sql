-- Contrôles d'une base restaurée (verify-restore.sh, dr-rebuild-host.sh) : propriétaires, droits,
-- RLS forcée par société (fail-closed sous mf_app) et décisions de roue non réécrivables.
-- Exécuté par le super-utilisateur de l'instance restaurée ; n'affiche aucune ligne métier.
DO $verify$
DECLARE
  restored_owner text;
  rls_enabled boolean;
  rls_forced boolean;
  app_policy_count integer;
BEGIN
  SELECT pg_get_userbyid(c.relowner), c.relrowsecurity, c.relforcerowsecurity
    INTO restored_owner, rls_enabled, rls_forced
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = 'public' AND c.relname = 'tenant';

  IF restored_owner IS DISTINCT FROM 'mf_owner' THEN
    RAISE EXCEPTION 'tenant owner mismatch: %', restored_owner;
  END IF;
  IF NOT COALESCE(rls_enabled, false) OR NOT COALESCE(rls_forced, false) THEN
    RAISE EXCEPTION 'tenant RLS is not enabled and forced';
  END IF;

  SELECT count(*)
    INTO app_policy_count
    FROM pg_policy p
    JOIN pg_class c ON c.oid = p.polrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_roles r ON r.oid = ANY (p.polroles)
   WHERE n.nspname = 'public' AND c.relname = 'tenant' AND r.rolname = 'mf_app';

  IF app_policy_count < 1 THEN
    RAISE EXCEPTION 'tenant has no policy assigned to mf_app';
  END IF;
END
$verify$;

BEGIN;
SET LOCAL ROLE mf_app;
DO $verify$
DECLARE
  visible_tenants integer;
BEGIN
  PERFORM set_config('app.tenant_id', '', true);
  SELECT count(*) INTO visible_tenants FROM public.tenant;
  IF visible_tenants <> 0 THEN
    RAISE EXCEPTION 'RLS fail-closed check exposed % tenants', visible_tenants;
  END IF;

  PERFORM set_config('app.tenant_id', '00000000-0000-4000-8000-000000000001', true);
  SELECT count(*) INTO visible_tenants FROM public.tenant;
  IF visible_tenants < 1 THEN
    RAISE EXCEPTION 'mf_app cannot read the authorized platform tenant';
  END IF;
END
$verify$;
ROLLBACK;

-- Every tenant-owned table must come back isolated, and recorded wheel decisions must stay immutable.
DO $verify$
DECLARE
  unprotected text;
  refused boolean := false;
BEGIN
  SELECT string_agg(c.relname, ', ' ORDER BY c.relname) INTO unprotected
    FROM pg_class c
    JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped
   WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p')
     AND NOT (c.relrowsecurity AND c.relforcerowsecurity);
  IF unprotected IS NOT NULL THEN
    RAISE EXCEPTION 'tenant tables restored without forced RLS: %', unprotected;
  END IF;

  IF to_regclass('public.iot_wheel_review_decision') IS NOT NULL THEN
    IF NOT EXISTS (
      SELECT 1 FROM pg_trigger
       WHERE tgrelid = 'public.iot_wheel_review_decision'::regclass
         AND tgname = 'tg_iot_review_decision_immutable' AND tgenabled = 'O'
    ) THEN
      RAISE EXCEPTION 'append-only trigger missing on wheel decisions';
    END IF;
    IF EXISTS (SELECT 1 FROM public.iot_wheel_review_decision) THEN
      BEGIN
        UPDATE public.iot_wheel_review_decision SET note = note;
      EXCEPTION WHEN OTHERS THEN
        refused := true;
      END;
      IF NOT refused THEN
        RAISE EXCEPTION 'restored wheel decisions can be rewritten';
      END IF;
    END IF;
  END IF;
END
$verify$;
