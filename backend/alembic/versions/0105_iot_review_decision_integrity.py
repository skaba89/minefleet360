"""Additive integrity for wheel review decisions (P02-B).

0104 bound a decision to its review event by (tenant, measurement, review_code) only:
- the decision site was not tied to the event site;
- assignee and actor were not tied to an account of the same tenant.

The application already derives these values; the database now enforces them too.
Constraints are added NOT VALID then validated, so existing rows that violate them make
the upgrade fail loudly instead of being silently kept. No row is rewritten or deleted.

Revision ID: 0105
Revises: 0104
"""

from app.core.migration_tools import run_sql

revision = "0105"
down_revision = "0104"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE iot_wheel_review_event
  ADD CONSTRAINT uq_iot_review_event_site UNIQUE (tenant_id, measurement_id, review_code, site_id);
ALTER TABLE iot_wheel_review_decision
  ADD CONSTRAINT fk_iot_review_decision__event_site
    FOREIGN KEY (tenant_id, measurement_id, review_code, site_id)
    REFERENCES iot_wheel_review_event (tenant_id, measurement_id, review_code, site_id)
    ON DELETE RESTRICT NOT VALID,
  ADD CONSTRAINT fk_iot_review_decision__assignee
    FOREIGN KEY (tenant_id, assignee_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT NOT VALID,
  ADD CONSTRAINT fk_iot_review_decision__actor
    FOREIGN KEY (tenant_id, actor_user_id)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT NOT VALID;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT fk_iot_review_decision__event_site;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT fk_iot_review_decision__assignee;
ALTER TABLE iot_wheel_review_decision VALIDATE CONSTRAINT fk_iot_review_decision__actor;
"""

# Dropping constraints removes no data: the downgrade is not destructive.
DOWNGRADE = r"""
ALTER TABLE iot_wheel_review_decision
  DROP CONSTRAINT fk_iot_review_decision__actor,
  DROP CONSTRAINT fk_iot_review_decision__assignee,
  DROP CONSTRAINT fk_iot_review_decision__event_site;
ALTER TABLE iot_wheel_review_event DROP CONSTRAINT uq_iot_review_event_site;
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    run_sql(DOWNGRADE)
