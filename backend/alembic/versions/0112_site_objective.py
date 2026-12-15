"""Objectifs par site et par indicateur (FINAL99 P7, lot 17) : saisies versionnées en ajout seul.

Chaque saisie est une version d'un objectif (site, indicateur) : définition (valeur cible, unité, sens souhaité,
durée de référence pour un total) ou retrait. Une version ne s'écrit jamais dans le passé (contrôle applicatif :
`valid_from` ≥ maintenant) ; aucune n'est modifiée ni supprimée (trigger `append_only`). La version suivante
remplace la précédente à partir de sa propre date d'effet. Aucun objectif n'est créé par défaut.

L'unité est liée à l'indicateur par contrainte, celle de `docs/INDICATORS.md` ; seul le coût porte une devise
(code ISO saisi). La concurrence est tranchée par l'unicité (site, indicateur, version).

Revision ID: 0112
Revises: 0111
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0112"
down_revision = "0111"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE site_objective (
  site_objective_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  indicator text NOT NULL,
  version integer NOT NULL,
  action text NOT NULL,
  target_value numeric(18, 3),
  unit text,
  direction text,
  period_days integer,
  valid_from timestamptz NOT NULL,
  valid_until timestamptz,
  reason text NOT NULL,
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_site_objective_version UNIQUE (tenant_id, site_id, indicator, version),
  CONSTRAINT fk_site_objective_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id) ON DELETE RESTRICT,
  CONSTRAINT fk_site_objective_site FOREIGN KEY (tenant_id, site_id)
    REFERENCES site (tenant_id, site_id) ON DELETE RESTRICT,
  CONSTRAINT fk_site_objective_created_by FOREIGN KEY (tenant_id, created_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_site_objective_version CHECK (version >= 1),
  CONSTRAINT ck_site_objective_indicator CHECK (indicator IN (
    'TECHNICAL_AVAILABILITY', 'MTBF', 'MTTR', 'UTILIZATION', 'PRODUCTIVITY', 'CYCLE_TIME',
    'FUEL_DISTRIBUTED', 'OPERATING_COST')),
  CONSTRAINT ck_site_objective_action CHECK (action IN ('DEFINE', 'WITHDRAW')),
  CONSTRAINT ck_site_objective_reason CHECK (char_length(btrim(reason)) BETWEEN 3 AND 500),
  CONSTRAINT ck_site_objective_validity CHECK (valid_until IS NULL OR valid_until > valid_from),
  -- Un retrait ne porte ni valeur, ni unité, ni sens, ni fin : il efface l'objectif à partir de sa date.
  CONSTRAINT ck_site_objective_withdraw CHECK (
    action = 'DEFINE' OR (target_value IS NULL AND unit IS NULL AND direction IS NULL
                          AND period_days IS NULL AND valid_until IS NULL)),
  CONSTRAINT ck_site_objective_define CHECK (
    action = 'WITHDRAW' OR (target_value IS NOT NULL AND target_value >= 0 AND unit IS NOT NULL
                            AND direction IN ('INCREASE', 'DECREASE'))),
  -- Unité de la définition de l'indicateur (docs/INDICATORS.md) ; une part ne dépasse pas 100 %.
  CONSTRAINT ck_site_objective_unit CHECK (action = 'WITHDRAW' OR (
    (indicator IN ('TECHNICAL_AVAILABILITY', 'UTILIZATION') AND unit = '%' AND target_value <= 100)
    OR (indicator IN ('MTBF', 'MTTR') AND unit = 'h')
    OR (indicator = 'PRODUCTIVITY' AND unit = 't/h')
    OR (indicator = 'CYCLE_TIME' AND unit = 'min')
    OR (indicator = 'FUEL_DISTRIBUTED' AND unit = 'L')
    OR (indicator = 'OPERATING_COST' AND unit ~ '^[A-Z]{3}$'))),
  -- Un total (litres, coût) n'a de sens que rapporté à une durée ; un taux ou une moyenne n'en a pas.
  CONSTRAINT ck_site_objective_period CHECK (action = 'WITHDRAW' OR (
    (indicator IN ('FUEL_DISTRIBUTED', 'OPERATING_COST') AND period_days IN (7, 30, 90))
    OR (indicator NOT IN ('FUEL_DISTRIBUTED', 'OPERATING_COST') AND period_days IS NULL)))
);
CREATE INDEX ix_site_objective_site ON site_objective (tenant_id, site_id, indicator, valid_from);
SELECT app.apply_tenant_rls('site_objective', 'SELECT, INSERT');
CREATE TRIGGER tg_site_objective_append_only
  BEFORE UPDATE OR DELETE ON site_objective
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

# Détruit l'historique des objectifs : refusé hors local/test/ci par guard_destructive.
DOWNGRADE = "DROP TABLE site_objective;"


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
