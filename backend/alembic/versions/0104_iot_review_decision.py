"""Append-only human decisions for a physical wheel review.

The review event ledger stays immutable. A decision references it and never updates it.

Revision ID: 0104
Revises: 0103
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0104"
down_revision = "0103"
branch_labels = None
depends_on = None

UPGRADE = r"""
CREATE TABLE iot_wheel_review_decision (
  decision_id uuid NOT NULL DEFAULT gen_random_uuid(),
  tenant_id uuid NOT NULL,
  site_id uuid NOT NULL,
  measurement_id uuid NOT NULL,
  review_code text NOT NULL,
  action text NOT NULL CHECK (action IN ('QUALIFIED', 'ASSIGNED', 'ACKNOWLEDGED', 'RESOLVED')),
  assignee_user_id uuid,
  note text NOT NULL CHECK (char_length(note) BETWEEN 1 AND 500),
  actor_user_id uuid NOT NULL,
  recorded_at timestamptz NOT NULL CHECK (isfinite(recorded_at)),
  CONSTRAINT pk_iot_wheel_review_decision PRIMARY KEY (decision_id),
  CONSTRAINT uq_iot_review_decision_action UNIQUE (tenant_id, measurement_id, review_code, action),
  CONSTRAINT fk_iot_review_decision__event FOREIGN KEY (tenant_id, measurement_id, review_code)
    REFERENCES iot_wheel_review_event (tenant_id, measurement_id, review_code) ON DELETE RESTRICT,
  CONSTRAINT ck_iot_review_decision_assignee CHECK (
    (action = 'ASSIGNED' AND assignee_user_id IS NOT NULL)
    OR (action <> 'ASSIGNED' AND assignee_user_id IS NULL)
  )
);
CREATE INDEX ix_iot_review_decision_event
  ON iot_wheel_review_decision (tenant_id, measurement_id, review_code, recorded_at);
SELECT app.apply_tenant_rls('iot_wheel_review_decision', 'SELECT, INSERT');
CREATE TRIGGER tg_iot_review_decision_immutable
  BEFORE UPDATE OR DELETE ON iot_wheel_review_decision
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

DOWNGRADE = r"""
DROP TABLE iot_wheel_review_decision;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
