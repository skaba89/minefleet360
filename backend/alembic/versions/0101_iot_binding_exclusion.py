"""Prevent overlapping historical and active wheel bindings.

Revision ID: 0101
Revises: 0100
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0101"
down_revision = "0100"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_wheel_binding
  ADD CONSTRAINT ex_iot_binding_sensor_overlap EXCLUDE USING gist
    (tenant_id WITH =, sensor_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&),
  ADD CONSTRAINT ex_iot_binding_position_overlap EXCLUDE USING gist
    (tenant_id WITH =, vehicle_id WITH =, position_code WITH =,
     tstzrange(valid_from, valid_to, '[)') WITH &&),
  ADD CONSTRAINT ex_iot_binding_tyre_overlap EXCLUDE USING gist
    (tenant_id WITH =, tyre_id WITH =, tstzrange(valid_from, valid_to, '[)') WITH &&)
    WHERE (tyre_id IS NOT NULL);
"""

DOWNGRADE = r"""
ALTER TABLE iot_wheel_binding
  DROP CONSTRAINT ex_iot_binding_tyre_overlap,
  DROP CONSTRAINT ex_iot_binding_position_overlap,
  DROP CONSTRAINT ex_iot_binding_sensor_overlap;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
