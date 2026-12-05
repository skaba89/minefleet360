"""Append-only wheel measurement storage; no ingestion endpoint.

Revision ID: 0095
Revises: 0094
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0095"
down_revision = "0094"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_sensor ADD CONSTRAINT uq_iot_sensor_measurement_scope
  UNIQUE (tenant_id, sensor_id, site_id, source_kind, sensor_kind);
CREATE TABLE iot_wheel_measurement (
  measurement_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  sensor_id uuid NOT NULL,
  site_id uuid NOT NULL,
  source_kind text NOT NULL,
  sensor_kind text NOT NULL,
  external_event_id text NOT NULL CHECK (char_length(btrim(external_event_id)) BETWEEN 1 AND 120),
  digest text NOT NULL CHECK (digest ~ '^[0-9a-f]{64}$'),
  measured_at timestamptz NOT NULL CHECK (isfinite(measured_at)),
  received_at timestamptz NOT NULL CHECK (isfinite(received_at)),
  pressure_kpa double precision CHECK (pressure_kpa BETWEEN 0 AND 3000),
  temperature_c double precision CHECK (temperature_c BETWEEN -80 AND 350),
  wheel_loose boolean,
  CONSTRAINT uq_iot_wheel_event UNIQUE (tenant_id, sensor_id, external_event_id),
  FOREIGN KEY (tenant_id, sensor_id, site_id, source_kind, sensor_kind)
    REFERENCES iot_sensor (tenant_id, sensor_id, site_id, source_kind, sensor_kind) ON DELETE RESTRICT,
  CHECK (
    (sensor_kind = 'TPMS' AND pressure_kpa IS NOT NULL AND wheel_loose IS NULL)
    OR (sensor_kind = 'HUB_TEMPERATURE' AND temperature_c IS NOT NULL
        AND pressure_kpa IS NULL AND wheel_loose IS NULL)
    OR (sensor_kind = 'WHEEL_LOOSENING' AND wheel_loose IS NOT NULL
        AND pressure_kpa IS NULL AND temperature_c IS NULL)
    OR (sensor_kind = 'COMBINED'
        AND (pressure_kpa IS NOT NULL OR temperature_c IS NOT NULL OR wheel_loose IS NOT NULL))
  )
);
CREATE INDEX ix_iot_wheel_measurement_site_time
  ON iot_wheel_measurement (tenant_id, site_id, measured_at DESC);
SELECT app.apply_tenant_rls('iot_wheel_measurement', 'SELECT, INSERT');
"""

DOWNGRADE = r"""
DROP TABLE iot_wheel_measurement;
ALTER TABLE iot_sensor DROP CONSTRAINT uq_iot_sensor_measurement_scope;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
