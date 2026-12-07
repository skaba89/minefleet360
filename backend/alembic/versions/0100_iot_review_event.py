"""Read-only review event ledger foundation.

Revision ID: 0100
Revises: 0099
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0100"
down_revision = "0099"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_wheel_measurement ADD CONSTRAINT uq_iot_measurement_review_scope
  UNIQUE (tenant_id, measurement_id, site_id);
CREATE TABLE iot_wheel_review_event (
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  measurement_id uuid NOT NULL,
  review_code text NOT NULL CHECK (review_code IN (
    'SIGNAL_REVIEW', 'INVALID_PRESSURE', 'LOW_PRESSURE', 'HIGH_PRESSURE',
    'INVALID_TEMPERATURE', 'HIGH_TEMPERATURE', 'LOOSENING_REVIEW'
  )),
  evaluated_at timestamptz NOT NULL CHECK (isfinite(evaluated_at)),
  PRIMARY KEY (tenant_id, measurement_id, review_code),
  FOREIGN KEY (tenant_id, measurement_id, site_id)
    REFERENCES iot_wheel_measurement (tenant_id, measurement_id, site_id) ON DELETE RESTRICT
);
CREATE INDEX ix_iot_review_site_time ON iot_wheel_review_event (tenant_id, site_id, evaluated_at DESC);
SELECT app.apply_tenant_rls('iot_wheel_review_event', 'SELECT');
"""

DOWNGRADE = r"""
DROP TABLE iot_wheel_review_event;
ALTER TABLE iot_wheel_measurement DROP CONSTRAINT uq_iot_measurement_review_scope;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
