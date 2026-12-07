"""Enforce same-site references for read-only wheel bindings.

Revision ID: 0099
Revises: 0098
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0099"
down_revision = "0098"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_sensor ADD CONSTRAINT uq_iot_sensor_binding_site UNIQUE (tenant_id, sensor_id, site_id);
ALTER TABLE vehicle ADD CONSTRAINT uq_vehicle_binding_site UNIQUE (tenant_id, vehicle_id, site_id);
ALTER TABLE tyre ADD CONSTRAINT uq_tyre_binding_site UNIQUE (tenant_id, tyre_id, site_id);
ALTER TABLE iot_wheel_binding
  ADD CONSTRAINT fk_iot_binding_sensor_site FOREIGN KEY (tenant_id, sensor_id, site_id)
    REFERENCES iot_sensor (tenant_id, sensor_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_vehicle_site FOREIGN KEY (tenant_id, vehicle_id, site_id)
    REFERENCES vehicle (tenant_id, vehicle_id, site_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_iot_binding_tyre_site FOREIGN KEY (tenant_id, tyre_id, site_id)
    REFERENCES tyre (tenant_id, tyre_id, site_id) ON DELETE RESTRICT;
"""

DOWNGRADE = r"""
ALTER TABLE iot_wheel_binding DROP CONSTRAINT fk_iot_binding_tyre_site,
  DROP CONSTRAINT fk_iot_binding_vehicle_site, DROP CONSTRAINT fk_iot_binding_sensor_site;
ALTER TABLE tyre DROP CONSTRAINT uq_tyre_binding_site;
ALTER TABLE vehicle DROP CONSTRAINT uq_vehicle_binding_site;
ALTER TABLE iot_sensor DROP CONSTRAINT uq_iot_sensor_binding_site;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
