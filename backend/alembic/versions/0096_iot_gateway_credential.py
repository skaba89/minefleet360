"""Tenant-scoped gateway credential storage; no public authentication endpoint.

Revision ID: 0096
Revises: 0095
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0096"
down_revision = "0095"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE iot_gateway_credential (
  credential_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  gateway_id uuid NOT NULL,
  site_id uuid NOT NULL,
  source_kind text NOT NULL CHECK (source_kind = 'PHYSICAL'),
  verifier text NOT NULL CHECK (verifier ~ '^[0-9a-f]{64}$'),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  CHECK (isfinite(created_at) AND isfinite(expires_at) AND expires_at > created_at),
  CHECK (revoked_at IS NULL OR (isfinite(revoked_at) AND revoked_at >= created_at)),
  UNIQUE (tenant_id, verifier),
  FOREIGN KEY (tenant_id, gateway_id, site_id, source_kind)
    REFERENCES iot_gateway (tenant_id, gateway_id, site_id, source_kind) ON DELETE RESTRICT
);
CREATE INDEX ix_iot_gateway_credential_scope
  ON iot_gateway_credential (tenant_id, gateway_id);
SELECT app.apply_tenant_rls('iot_gateway_credential', 'SELECT, INSERT');
"""

DOWNGRADE = r"""
DROP TABLE iot_gateway_credential;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
