"""Historique de la qualité des données (FINAL99 P7, lot 08) : exécutions et résultats en ajout seul.

Une exécution fige, pour un périmètre (société entière ou un site), le résultat de chaque contrôle : nombre de
données examinées, nombre d'anomalies et état. Aucun exemple n'est recopié (ni engin, ni pesée, ni capteur) :
l'historique ne garde que des totaux. Rien à examiner n'est jamais « conforme » : la contrainte
`ck_data_quality_result_counts` lie chaque état à ses compteurs.

Revision ID: 0111
Revises: 0110
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0111"
down_revision = "0110"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE data_quality_run (
  data_quality_run_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid,
  period_days integer NOT NULL,
  period_start timestamptz NOT NULL,
  period_end timestamptz NOT NULL,
  trigger_source text NOT NULL,
  outcome text NOT NULL,
  requested_by uuid NOT NULL,
  started_at timestamptz NOT NULL,
  finished_at timestamptz NOT NULL,
  CONSTRAINT uq_data_quality_run_tenant UNIQUE (tenant_id, data_quality_run_id),
  CONSTRAINT fk_data_quality_run_tenant FOREIGN KEY (tenant_id) REFERENCES tenant (tenant_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_run_site FOREIGN KEY (tenant_id, site_id)
    REFERENCES site (tenant_id, site_id) ON DELETE RESTRICT,
  CONSTRAINT fk_data_quality_run_requested_by FOREIGN KEY (tenant_id, requested_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_data_quality_run_period CHECK (
    period_days BETWEEN 1 AND 90 AND period_start < period_end),
  CONSTRAINT ck_data_quality_run_times CHECK (started_at <= finished_at),
  CONSTRAINT ck_data_quality_run_trigger CHECK (trigger_source IN ('API')),
  CONSTRAINT ck_data_quality_run_outcome CHECK (outcome IN ('COMPLETE', 'PARTIAL', 'FAILED'))
);
CREATE INDEX ix_data_quality_run_period ON data_quality_run (tenant_id, period_end DESC);
CREATE INDEX ix_data_quality_run_site ON data_quality_run (tenant_id, site_id, period_end DESC);
SELECT app.apply_tenant_rls('data_quality_run', 'SELECT, INSERT');
CREATE TRIGGER tg_data_quality_run_append_only
  BEFORE UPDATE OR DELETE ON data_quality_run
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();

CREATE TABLE data_quality_result (
  tenant_id uuid NOT NULL,
  data_quality_run_id uuid NOT NULL,
  check_code text NOT NULL,
  check_version integer NOT NULL,
  domain text NOT NULL,
  period_bound boolean NOT NULL,
  data_source text NOT NULL,
  state text NOT NULL,
  examined integer,
  anomalies integer,
  error_code text,
  CONSTRAINT pk_data_quality_result PRIMARY KEY (tenant_id, data_quality_run_id, check_code),
  CONSTRAINT fk_data_quality_result_run FOREIGN KEY (tenant_id, data_quality_run_id)
    REFERENCES data_quality_run (tenant_id, data_quality_run_id) ON DELETE RESTRICT,
  CONSTRAINT ck_data_quality_result_version CHECK (check_version >= 1),
  CONSTRAINT ck_data_quality_result_domain CHECK (domain IN ('FLEET', 'DISPATCH', 'GPS', 'IOT')),
  CONSTRAINT ck_data_quality_result_state CHECK (state IN (
    'CONFORME', 'NON_CONFORME', 'NON_EVALUE', 'NON_AUTORISE', 'DONNEES_INSUFFISANTES', 'INDISPONIBLE')),
  CONSTRAINT ck_data_quality_result_counts CHECK (
    (state = 'CONFORME' AND examined > 0 AND anomalies = 0)
    OR (state = 'NON_CONFORME' AND anomalies > 0 AND anomalies <= examined)
    OR (state = 'DONNEES_INSUFFISANTES' AND examined = 0 AND anomalies = 0)
    OR (state IN ('NON_EVALUE', 'NON_AUTORISE', 'INDISPONIBLE') AND examined IS NULL AND anomalies IS NULL)),
  CONSTRAINT ck_data_quality_result_error CHECK (
    (state = 'INDISPONIBLE') = (error_code IS NOT NULL)
    AND (error_code IS NULL OR error_code IN ('QUERY_FAILED', 'TIMEOUT')))
);
CREATE INDEX ix_data_quality_result_check ON data_quality_result (tenant_id, check_code, data_quality_run_id);
SELECT app.apply_tenant_rls('data_quality_result', 'SELECT, INSERT');
CREATE TRIGGER tg_data_quality_result_append_only
  BEFORE UPDATE OR DELETE ON data_quality_result
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

# Détruit l'historique : refusé hors local/test/ci par guard_destructive.
DOWNGRADE = "DROP TABLE data_quality_result; DROP TABLE data_quality_run;"


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
