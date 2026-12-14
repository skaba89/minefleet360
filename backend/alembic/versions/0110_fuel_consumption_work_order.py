"""Écart de consommation transmis à l'atelier (P06-C) : lien en ajout seul vers l'ordre de travail demandé.

L'ordre de travail suit le circuit habituel de l'atelier ; cette table garde seulement son origine.

Revision ID: 0110
Revises: 0109
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0110"
down_revision = "0109"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE fuel_consumption_work_order (
  work_order_id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  fuel_issue_id uuid NOT NULL,
  meter_kind text NOT NULL,
  linked_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CONSTRAINT fk_fuel_consumption_work_order_order FOREIGN KEY (tenant_id, work_order_id)
    REFERENCES work_order (tenant_id, work_order_id) ON DELETE RESTRICT,
  CONSTRAINT fk_fuel_consumption_work_order_issue FOREIGN KEY (tenant_id, fuel_issue_id)
    REFERENCES fuel_issue (tenant_id, fuel_issue_id) ON DELETE RESTRICT,
  CONSTRAINT ck_fuel_consumption_work_order_meter CHECK (meter_kind IN ('ODOMETER', 'HOUR_METER'))
);
CREATE INDEX ix_fuel_consumption_work_order_issue
  ON fuel_consumption_work_order (tenant_id, fuel_issue_id, meter_kind, linked_at DESC);
SELECT app.apply_tenant_rls('fuel_consumption_work_order', 'SELECT, INSERT');
CREATE TRIGGER tg_fuel_consumption_work_order_append_only
  BEFORE UPDATE OR DELETE ON fuel_consumption_work_order
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

DOWNGRADE = "DROP TABLE fuel_consumption_work_order;"


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
