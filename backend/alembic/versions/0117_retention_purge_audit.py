"""Purges de conservation GPS tracées, approuvées et alignées sur la simulation (FINAL99 P11-12).

Corrige les deux défauts de purge prouvés par P7-10 (``tests/test_retention_simulation.py``, ex-``xfail``
stricts) et un troisième constaté au même endroit (docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md §9) :

1. ``app.purge_gps_positions`` supprimait sans aucune trace d'audit : elle écrit maintenant, à chaque
   exécution réelle, un événement ``gps.retention.purge`` (acteur SYSTEM) par société touchée (borne, lignes
   supprimées, lignes préservées, référence d'approbation) et un récapitulatif dans le contexte plateforme
   (même quand rien n'est supprimé) ;
2. ``fleet_gps_quarantined_position`` n'avait aucun chemin de purge : nouvelle fonction propriétaire
   ``app.purge_gps_quarantined_positions`` qui ne supprime que les positions **rejetées motivées**
   (``DISCARDED``) reçues avant la borne ; une position ``PENDING`` n'a pas été revue et n'est jamais purgée ;
3. la purge réelle ignorait les exceptions que la simulation annonce : les positions d'un engin portant une
   alerte GPS ouverte ou un incident HSE ouvert (``REPORTED``, ``INVESTIGATING``) sont désormais préservées,
   comme ``app/governance/retention.py`` le rapporte.

Aucune durée n'est fixée ici : la borne reste un paramètre. Garde-fous en base, en plus de la commande :

- 7 jours d'historique minimum (inchangé, MF002) ;
- une exécution réelle (``p_dry_run = false``) exige la référence de la décision qui approuve la durée,
  posée par l'appelant dans ``app.retention_approval_ref`` (transaction), au format d'une référence (pas de
  texte libre ni de donnée personnelle) ; sinon refus MF003 avant toute suppression ;
- fonctions ``SECURITY DEFINER`` du propriétaire, ``EXECUTE`` retiré à ``PUBLIC`` (jamais ``mf_app``).

Lecture des exceptions et écriture d'audit sous RLS forcée : le propriétaire n'a ni ``BYPASSRLS`` ni
politique sur ``gps_alert``, ``hse_incident`` et ``audit_event``. Des politiques ``TO mf_owner`` bornées à
``app.current_tenant_id()`` lui sont données (modèle de 0080/0082), et la fonction pose le contexte de
chaque société tour à tour puis restaure celui de l'appelant. L'insertion d'audit est limitée aux deux
actions de purge, acteur SYSTEM, issue SUCCESS. Les tables purgées gardent le mécanisme de 0056 (RLS non
forcée le temps de la transaction, restaurée avant de rendre la main).

Revision ID: 0117
Revises: 0116
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0117"
down_revision = "0116"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE POLICY retention_owner_select ON gps_alert
  FOR SELECT TO mf_owner USING (tenant_id = app.current_tenant_id());
CREATE POLICY retention_owner_select ON hse_incident
  FOR SELECT TO mf_owner USING (tenant_id = app.current_tenant_id());
CREATE POLICY retention_owner_audit_insert ON audit_event
  FOR INSERT TO mf_owner
  WITH CHECK (
    tenant_id = app.current_tenant_id()
    AND actor_kind = 'SYSTEM'
    AND actor_user_id IS NULL
    AND action IN ('gps.retention.purge', 'gps.quarantine.retention.purge')
    AND entity_type IN ('fleet_gps_position', 'fleet_gps_quarantined_position')
    AND outcome = 'SUCCESS'
  );

-- Référence d'approbation lue dans la transaction de l'appelant ; refus si absente ou mal formée.
CREATE FUNCTION app.retention_approval_ref() RETURNS text LANGUAGE plpgsql STABLE AS $$
DECLARE v text := NULLIF(btrim(current_setting('app.retention_approval_ref', true)), '');
BEGIN
  IF v IS NULL OR v !~ '^[A-Za-z0-9][A-Za-z0-9._:/#-]{2,79}$' THEN
    RAISE EXCEPTION 'purge réelle refusée : référence d''approbation de la durée absente ou invalide'
      USING ERRCODE = 'MF003';
  END IF;
  RETURN v;
END $$;
REVOKE ALL ON FUNCTION app.retention_approval_ref() FROM PUBLIC;

DROP FUNCTION app.purge_gps_positions(timestamptz, boolean);
CREATE FUNCTION app.purge_gps_positions(p_cutoff timestamptz, p_dry_run boolean DEFAULT true)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  v_ref text;
  v_caller text := current_setting('app.tenant_id', true);
  v_tenant uuid;
  v_deleted bigint;
  v_preserved bigint;
  v_total bigint := 0;
  v_tenants integer := 0;
BEGIN
  IF p_cutoff > now() - interval '7 days' THEN
    RAISE EXCEPTION 'date limite trop récente : 7 jours d''historique minimum' USING ERRCODE = 'MF002';
  END IF;
  IF NOT p_dry_run THEN
    v_ref := app.retention_approval_ref();  -- MF003 avant toute écriture
  END IF;
  -- Le propriétaire n'est pas soumis à la RLS forcée ici : la purge parcourt toutes les sociétés, une à une.
  EXECUTE 'ALTER TABLE public.fleet_gps_position NO FORCE ROW LEVEL SECURITY';
  FOR v_tenant IN
    SELECT DISTINCT p.tenant_id FROM public.fleet_gps_position p WHERE p.recorded_at < p_cutoff ORDER BY 1
  LOOP
    -- Contexte de la société : lecture des exceptions (alerte, incident) et écriture d'audit sous RLS.
    PERFORM set_config('app.tenant_id', v_tenant::text, true);
    SELECT count(*) INTO v_preserved FROM public.fleet_gps_position x
     WHERE x.tenant_id = v_tenant AND x.recorded_at < p_cutoff
       AND (EXISTS (SELECT 1 FROM public.gps_alert a WHERE a.tenant_id = x.tenant_id
                     AND a.vehicle_id = x.vehicle_id AND a.closed_at IS NULL)
            OR EXISTS (SELECT 1 FROM public.hse_incident i WHERE i.tenant_id = x.tenant_id
                        AND i.vehicle_id = x.vehicle_id AND i.status IN ('REPORTED', 'INVESTIGATING')));
    IF p_dry_run THEN
      SELECT count(*) - v_preserved INTO v_deleted FROM public.fleet_gps_position x
       WHERE x.tenant_id = v_tenant AND x.recorded_at < p_cutoff;
    ELSE
      PERFORM set_config('app.gps_retention_purge', 'on', true);
      DELETE FROM public.fleet_gps_position x
       WHERE x.tenant_id = v_tenant AND x.recorded_at < p_cutoff
         AND NOT EXISTS (SELECT 1 FROM public.gps_alert a WHERE a.tenant_id = x.tenant_id
                          AND a.vehicle_id = x.vehicle_id AND a.closed_at IS NULL)
         AND NOT EXISTS (SELECT 1 FROM public.hse_incident i WHERE i.tenant_id = x.tenant_id
                          AND i.vehicle_id = x.vehicle_id AND i.status IN ('REPORTED', 'INVESTIGATING'));
      GET DIAGNOSTICS v_deleted = ROW_COUNT;
      PERFORM set_config('app.gps_retention_purge', 'off', true);
      INSERT INTO public.audit_event (tenant_id, actor_kind, action, entity_type, outcome, reason, after_data)
      VALUES (v_tenant, 'SYSTEM', 'gps.retention.purge', 'fleet_gps_position', 'SUCCESS',
              'purge de conservation approuvée : ' || v_ref,
              jsonb_build_object('cutoff', p_cutoff, 'deleted_rows', v_deleted, 'preserved_rows', v_preserved,
                                 'approval_ref', v_ref, 'scope', 'tenant'));
    END IF;
    v_total := v_total + v_deleted;
    v_tenants := v_tenants + 1;
  END LOOP;
  IF NOT p_dry_run THEN
    PERFORM set_config('app.tenant_id', app.platform_tenant_id()::text, true);
    INSERT INTO public.audit_event (tenant_id, actor_kind, action, entity_type, outcome, reason, after_data)
    VALUES (app.platform_tenant_id(), 'SYSTEM', 'gps.retention.purge', 'fleet_gps_position', 'SUCCESS',
            'purge de conservation approuvée : ' || v_ref,
            jsonb_build_object('cutoff', p_cutoff, 'deleted_rows', v_total, 'tenants', v_tenants,
                               'approval_ref', v_ref, 'scope', 'platform'));
  END IF;
  PERFORM set_config('app.tenant_id', COALESCE(v_caller, ''), true);
  EXECUTE 'ALTER TABLE public.fleet_gps_position FORCE ROW LEVEL SECURITY';
  RETURN v_total;
END $$;
REVOKE ALL ON FUNCTION app.purge_gps_positions(timestamptz, boolean) FROM PUBLIC;

-- Quarantaine : seules les positions rejetées motivées (DISCARDED) ; PENDING attend une revue humaine.
CREATE FUNCTION app.purge_gps_quarantined_positions(p_cutoff timestamptz, p_dry_run boolean DEFAULT true)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
  v_ref text;
  v_caller text := current_setting('app.tenant_id', true);
  v_tenant uuid;
  v_deleted bigint;
  v_pending bigint;
  v_total bigint := 0;
  v_tenants integer := 0;
BEGIN
  IF p_cutoff > now() - interval '7 days' THEN
    RAISE EXCEPTION 'date limite trop récente : 7 jours d''historique minimum' USING ERRCODE = 'MF002';
  END IF;
  IF NOT p_dry_run THEN
    v_ref := app.retention_approval_ref();
  END IF;
  EXECUTE 'ALTER TABLE public.fleet_gps_quarantined_position NO FORCE ROW LEVEL SECURITY';
  FOR v_tenant IN
    SELECT DISTINCT q.tenant_id FROM public.fleet_gps_quarantined_position q
     WHERE q.received_at < p_cutoff ORDER BY 1
  LOOP
    PERFORM set_config('app.tenant_id', v_tenant::text, true);
    SELECT count(*) INTO v_pending FROM public.fleet_gps_quarantined_position q
     WHERE q.tenant_id = v_tenant AND q.received_at < p_cutoff AND q.status = 'PENDING';
    IF p_dry_run THEN
      SELECT count(*) INTO v_deleted FROM public.fleet_gps_quarantined_position q
       WHERE q.tenant_id = v_tenant AND q.received_at < p_cutoff AND q.status = 'DISCARDED';
    ELSE
      DELETE FROM public.fleet_gps_quarantined_position q
       WHERE q.tenant_id = v_tenant AND q.received_at < p_cutoff AND q.status = 'DISCARDED';
      GET DIAGNOSTICS v_deleted = ROW_COUNT;
      INSERT INTO public.audit_event (tenant_id, actor_kind, action, entity_type, outcome, reason, after_data)
      VALUES (v_tenant, 'SYSTEM', 'gps.quarantine.retention.purge', 'fleet_gps_quarantined_position',
              'SUCCESS', 'purge de conservation approuvée : ' || v_ref,
              jsonb_build_object('cutoff', p_cutoff, 'deleted_rows', v_deleted, 'preserved_rows', v_pending,
                                 'approval_ref', v_ref, 'scope', 'tenant'));
    END IF;
    v_total := v_total + v_deleted;
    v_tenants := v_tenants + 1;
  END LOOP;
  IF NOT p_dry_run THEN
    PERFORM set_config('app.tenant_id', app.platform_tenant_id()::text, true);
    INSERT INTO public.audit_event (tenant_id, actor_kind, action, entity_type, outcome, reason, after_data)
    VALUES (app.platform_tenant_id(), 'SYSTEM', 'gps.quarantine.retention.purge',
            'fleet_gps_quarantined_position', 'SUCCESS', 'purge de conservation approuvée : ' || v_ref,
            jsonb_build_object('cutoff', p_cutoff, 'deleted_rows', v_total, 'tenants', v_tenants,
                               'approval_ref', v_ref, 'scope', 'platform'));
  END IF;
  PERFORM set_config('app.tenant_id', COALESCE(v_caller, ''), true);
  EXECUTE 'ALTER TABLE public.fleet_gps_quarantined_position FORCE ROW LEVEL SECURITY';
  RETURN v_total;
END $$;
REVOKE ALL ON FUNCTION app.purge_gps_quarantined_positions(timestamptz, boolean) FROM PUBLIC;
"""

# Retour à la fonction de 0056, à l'identique (globale, sans trace ni exception) : seulement en test.
DOWNGRADE = r"""
DROP FUNCTION app.purge_gps_quarantined_positions(timestamptz, boolean);
DROP FUNCTION app.purge_gps_positions(timestamptz, boolean);
CREATE FUNCTION app.purge_gps_positions(p_cutoff timestamptz, p_dry_run boolean DEFAULT true)
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE n bigint;
BEGIN
  IF p_cutoff > now() - interval '7 days' THEN
    RAISE EXCEPTION 'date limite trop récente : 7 jours d''historique minimum' USING ERRCODE = 'MF002';
  END IF;
  -- Le propriétaire n'est pas soumis à la RLS forcée ici : la purge porte sur tous les tenants (rétention globale).
  EXECUTE 'ALTER TABLE public.fleet_gps_position NO FORCE ROW LEVEL SECURITY';
  IF p_dry_run THEN
    SELECT count(*) INTO n FROM public.fleet_gps_position WHERE recorded_at < p_cutoff;
  ELSE
    PERFORM set_config('app.gps_retention_purge', 'on', true);
    DELETE FROM public.fleet_gps_position WHERE recorded_at < p_cutoff;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM set_config('app.gps_retention_purge', 'off', true);
  END IF;
  EXECUTE 'ALTER TABLE public.fleet_gps_position FORCE ROW LEVEL SECURITY';
  RETURN n;
END $$;
REVOKE ALL ON FUNCTION app.purge_gps_positions(timestamptz, boolean) FROM PUBLIC;
DROP FUNCTION app.retention_approval_ref();
DROP POLICY retention_owner_audit_insert ON audit_event;
DROP POLICY retention_owner_select ON hse_incident;
DROP POLICY retention_owner_select ON gps_alert;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
