"""Responsable d'un dossier d'anomalie de pompe (P03-C) : registre d'affectations en ajout seul.

Les dossiers et leurs événements (0034, 0035) ne changent pas : l'affectation désigne une personne, elle ne
fait pas avancer le traitement. Le responsable en cours est la dernière affectation ; `assigned_at` est pris
sous le verrou du dossier (`clock_timestamp`), donc croissant même entre transactions concurrentes.

Revision ID: 0108
Revises: 0107
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0108"
down_revision = "0107"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE fuel_pump_anomaly_assignment (
  fuel_pump_anomaly_assignment_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  fuel_pump_anomaly_case_id uuid NOT NULL,
  assignee_user_id uuid NOT NULL,
  reason text,
  actor_user_id uuid NOT NULL,
  assigned_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT fk_fuel_anomaly_assignment_case FOREIGN KEY (tenant_id, fuel_pump_anomaly_case_id)
    REFERENCES fuel_pump_anomaly_case (tenant_id, fuel_pump_anomaly_case_id) ON DELETE RESTRICT,
  CONSTRAINT fk_fuel_anomaly_assignment_assignee FOREIGN KEY (tenant_id, assignee_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT fk_fuel_anomaly_assignment_actor FOREIGN KEY (tenant_id, actor_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  CONSTRAINT ck_fuel_anomaly_assignment_reason CHECK (char_length(reason) BETWEEN 10 AND 2000)
);
CREATE INDEX ix_fuel_anomaly_assignment_case
  ON fuel_pump_anomaly_assignment (tenant_id, fuel_pump_anomaly_case_id, assigned_at DESC);
SELECT app.apply_tenant_rls('fuel_pump_anomaly_assignment', 'SELECT, INSERT');
CREATE TRIGGER tg_fuel_pump_anomaly_assignment_append_only
  BEFORE UPDATE OR DELETE ON fuel_pump_anomaly_assignment
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

DOWNGRADE = "DROP TABLE fuel_pump_anomaly_assignment;"


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
