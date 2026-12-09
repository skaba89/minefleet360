"""Allow append-only review records; no automatic alert activation.

Revision ID: 0102
Revises: 0101
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0102"
down_revision = "0101"
branch_labels = None
depends_on = None

UPGRADE = r"""
GRANT INSERT ON iot_wheel_review_event TO mf_app;
CREATE TRIGGER tg_iot_review_immutable BEFORE UPDATE OR DELETE ON iot_wheel_review_event
  FOR EACH ROW EXECUTE FUNCTION app.tg_append_only();
"""

DOWNGRADE = r"""
REVOKE INSERT ON iot_wheel_review_event FROM mf_app;
DROP TRIGGER tg_iot_review_immutable ON iot_wheel_review_event;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
