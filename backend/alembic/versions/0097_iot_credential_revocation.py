"""Append-only credential revocation ledger.

Revision ID: 0097
Revises: 0096
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0097"
down_revision = "0096"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_gateway_credential
  ADD CONSTRAINT uq_iot_credential_tenant_id UNIQUE (tenant_id, credential_id);
CREATE TABLE iot_credential_revocation (
  tenant_id uuid NOT NULL,
  credential_id uuid NOT NULL,
  revoked_at timestamptz NOT NULL DEFAULT now() CHECK (isfinite(revoked_at)),
  PRIMARY KEY (tenant_id, credential_id),
  FOREIGN KEY (tenant_id, credential_id)
    REFERENCES iot_gateway_credential (tenant_id, credential_id) ON DELETE RESTRICT
);
SELECT app.apply_tenant_rls('iot_credential_revocation', 'SELECT, INSERT');
"""

DOWNGRADE = r"""
DROP TABLE iot_credential_revocation;
ALTER TABLE iot_gateway_credential DROP CONSTRAINT uq_iot_credential_tenant_id;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
