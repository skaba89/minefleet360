"""Effective-dated wheel bindings; no activation endpoint.

Revision ID: 0098
Revises: 0097
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0098"
down_revision = "0097"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE iot_wheel_binding (
  binding_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  sensor_id uuid NOT NULL,
  vehicle_id uuid NOT NULL,
  tyre_id uuid,
  position_code text NOT NULL CHECK (position_code ~ '^[A-Z0-9-]{1,16}$'),
  valid_from timestamptz NOT NULL CHECK (isfinite(valid_from)),
  valid_to timestamptz CHECK (isfinite(valid_to) AND valid_to > valid_from),
  FOREIGN KEY (tenant_id, site_id) REFERENCES site (tenant_id, site_id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, sensor_id) REFERENCES iot_sensor (tenant_id, sensor_id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, vehicle_id) REFERENCES vehicle (tenant_id, vehicle_id) ON DELETE RESTRICT,
  FOREIGN KEY (tenant_id, tyre_id) REFERENCES tyre (tenant_id, tyre_id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_iot_binding_active_sensor ON iot_wheel_binding (tenant_id, sensor_id)
  WHERE valid_to IS NULL;
CREATE UNIQUE INDEX uq_iot_binding_active_position ON iot_wheel_binding (tenant_id, vehicle_id, position_code)
  WHERE valid_to IS NULL;
CREATE INDEX ix_iot_binding_sensor_time ON iot_wheel_binding (tenant_id, sensor_id, valid_from);
SELECT app.apply_tenant_rls('iot_wheel_binding', 'SELECT');
"""

DOWNGRADE = r"""
DROP TABLE iot_wheel_binding;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
