"""Suite donnée à un écart de consommation (P06-C) : registre de vérifications en ajout seul.

Un écart n'est pas enregistré : il est recalculé à chaque lecture. La vérification garde donc la consommation et
la référence vues par la personne ; si le calcul change ensuite (ravitaillement approuvé tardivement), elle ne
vaut plus pour le nouvel écart. `reviewed_at` est pris sous verrou (`clock_timestamp`), donc croissant.

Revision ID: 0109
Revises: 0108
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0109"
down_revision = "0108"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE fuel_consumption_review (
  fuel_consumption_review_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  fuel_issue_id uuid NOT NULL,
  meter_kind text NOT NULL,
  rate numeric(14,3) NOT NULL,
  comparison_rate numeric(14,3) NOT NULL,
  excess_liters numeric(14,3) NOT NULL,
  outcome text NOT NULL,
  comment text NOT NULL,
  actor_user_id uuid NOT NULL,
  reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT fk_fuel_consumption_review_issue FOREIGN KEY (tenant_id, fuel_issue_id)
    REFERENCES fuel_issue (tenant_id, fuel_issue_id) ON DELETE RESTRICT,
  CONSTRAINT fk_fuel_consumption_review_actor FOREIGN KEY (tenant_id, actor_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_fuel_consumption_review_meter CHECK (meter_kind IN ('ODOMETER', 'HOUR_METER')),
  CONSTRAINT ck_fuel_consumption_review_outcome CHECK (
    outcome IN ('EXPLAINED', 'DATA_ERROR', 'MECHANICAL_CHECK', 'MONITOR')),
  CONSTRAINT ck_fuel_consumption_review_comment CHECK (char_length(comment) BETWEEN 10 AND 2000)
);
CREATE INDEX ix_fuel_consumption_review_issue
  ON fuel_consumption_review (tenant_id, fuel_issue_id, meter_kind, reviewed_at DESC);
SELECT app.apply_tenant_rls('fuel_consumption_review', 'SELECT, INSERT');
CREATE TRIGGER tg_fuel_consumption_review_append_only
  BEFORE UPDATE OR DELETE ON fuel_consumption_review
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

DOWNGRADE = "DROP TABLE fuel_consumption_review;"


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
