"""Governed approval of an immutable mining route revision.

Revision ID: 0092
Revises: 0091
"""

from app.core.migration_tools import guard_destructive, run_sql

revision = "0092"
down_revision = "0091"
branch_labels = None
depends_on = None

UPGRADE = r"""
ALTER TABLE mining_route_revision DROP CONSTRAINT mining_route_revision_status_check;
ALTER TABLE mining_route_revision
  ADD CONSTRAINT mining_route_revision_status_check CHECK (status IN ('DRAFT', 'APPROVED')),
  ADD COLUMN approved_report_id uuid,
  ADD COLUMN approved_by uuid,
  ADD COLUMN approved_at timestamptz,
  ADD CONSTRAINT fk_mrr__approved_report
    FOREIGN KEY (tenant_id, site_id, revision_id, approved_report_id)
    REFERENCES mining_readiness_report (tenant_id, site_id, revision_id, report_id) ON DELETE RESTRICT,
  ADD CONSTRAINT fk_mrr__approved_by
    FOREIGN KEY (tenant_id, approved_by)
    REFERENCES user_account (tenant_id, user_account_id) ON DELETE RESTRICT,
  ADD CONSTRAINT ck_mrr__approval_fields CHECK (
    (status = 'DRAFT' AND approved_report_id IS NULL AND approved_by IS NULL AND approved_at IS NULL)
    OR
    (status = 'APPROVED' AND approved_report_id IS NOT NULL
      AND approved_by IS NOT NULL AND approved_at IS NOT NULL)
  );
SELECT app.apply_tenant_rls('mining_route_revision', 'SELECT, INSERT, UPDATE');

CREATE FUNCTION app.check_mining_route_revision_approval() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER AS $revision_approval$
DECLARE
  report_author uuid;
  finding_total integer;
  technical_actor uuid;
  hse_actor uuid;
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.status <> 'DRAFT' THEN
      RAISE EXCEPTION 'new mining revision must be a draft' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
  END IF;
  IF (NEW.tenant_id, NEW.site_id, NEW.revision_id, NEW.version, NEW.provenance, NEW.created_at)
    IS DISTINCT FROM
    (OLD.tenant_id, OLD.site_id, OLD.revision_id, OLD.version, OLD.provenance, OLD.created_at) THEN
    RAISE EXCEPTION 'mining revision identity and survey metadata are immutable'
      USING ERRCODE = '23514';
  END IF;
  IF OLD.status <> 'DRAFT' OR NEW.status <> 'APPROVED' THEN
    RAISE EXCEPTION 'invalid mining revision approval transition' USING ERRCODE = '23514';
  END IF;
  SELECT actor_user_id, jsonb_array_length(findings)
    INTO report_author, finding_total
    FROM mining_readiness_report
    WHERE tenant_id = NEW.tenant_id AND site_id = NEW.site_id
      AND revision_id = NEW.revision_id AND report_id = NEW.approved_report_id;
  SELECT actor_user_id INTO technical_actor FROM mining_review_decision
    WHERE tenant_id = NEW.tenant_id AND site_id = NEW.site_id
      AND revision_id = NEW.revision_id AND report_id = NEW.approved_report_id
      AND stage = 'TECHNICAL' AND decision = 'APPROVED';
  SELECT actor_user_id INTO hse_actor FROM mining_review_decision
    WHERE tenant_id = NEW.tenant_id AND site_id = NEW.site_id
      AND revision_id = NEW.revision_id AND report_id = NEW.approved_report_id
      AND stage = 'HSE' AND decision = 'APPROVED';
  IF report_author IS NULL OR finding_total <> 0 OR technical_actor IS NULL OR hse_actor IS NULL
    OR NEW.approved_by IN (report_author, technical_actor, hse_actor) THEN
    RAISE EXCEPTION 'approved revision requires independent complete reviews'
      USING ERRCODE = '23514';
  END IF;
  RETURN NEW;
END;
$revision_approval$;
CREATE TRIGGER trg_mining_route_revision_approval
  BEFORE INSERT OR UPDATE ON mining_route_revision
  FOR EACH ROW EXECUTE FUNCTION app.check_mining_route_revision_approval();

CREATE FUNCTION app.require_mining_revision_draft() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER AS $revision_draft$
DECLARE
  scoped_tenant uuid := COALESCE(NEW.tenant_id, OLD.tenant_id);
  scoped_site uuid := COALESCE(NEW.site_id, OLD.site_id);
  scoped_revision uuid := COALESCE(NEW.revision_id, OLD.revision_id);
  revision_status text;
BEGIN
  SELECT status INTO revision_status
    FROM mining_route_revision
    WHERE tenant_id = scoped_tenant AND site_id = scoped_site
      AND revision_id = scoped_revision;
  IF revision_status IS NOT NULL AND revision_status <> 'DRAFT' THEN
    RAISE EXCEPTION 'approved mining revision is immutable' USING ERRCODE = '23514';
  END IF;
  RETURN COALESCE(NEW, OLD);
END;
$revision_draft$;
CREATE TRIGGER trg_mining_route_node_draft
  BEFORE INSERT OR UPDATE OR DELETE ON mining_route_node
  FOR EACH ROW EXECUTE FUNCTION app.require_mining_revision_draft();
CREATE TRIGGER trg_mining_route_segment_draft
  BEFORE INSERT OR UPDATE OR DELETE ON mining_route_segment
  FOR EACH ROW EXECUTE FUNCTION app.require_mining_revision_draft();
CREATE TRIGGER trg_mining_road_restriction_draft
  BEFORE INSERT OR UPDATE OR DELETE ON mining_road_restriction
  FOR EACH ROW EXECUTE FUNCTION app.require_mining_revision_draft();
CREATE TRIGGER trg_mining_road_allowed_category_draft
  BEFORE INSERT OR UPDATE OR DELETE ON mining_road_allowed_category
  FOR EACH ROW EXECUTE FUNCTION app.require_mining_revision_draft();
"""

DOWNGRADE = r"""
DROP TRIGGER trg_mining_road_allowed_category_draft ON mining_road_allowed_category;
DROP TRIGGER trg_mining_road_restriction_draft ON mining_road_restriction;
DROP TRIGGER trg_mining_route_segment_draft ON mining_route_segment;
DROP TRIGGER trg_mining_route_node_draft ON mining_route_node;
DROP FUNCTION app.require_mining_revision_draft();
DROP TRIGGER trg_mining_route_revision_approval ON mining_route_revision;
DROP FUNCTION app.check_mining_route_revision_approval();
ALTER TABLE mining_route_revision DROP CONSTRAINT ck_mrr__approval_fields;
ALTER TABLE mining_route_revision DROP CONSTRAINT fk_mrr__approved_by;
ALTER TABLE mining_route_revision DROP CONSTRAINT fk_mrr__approved_report;
ALTER TABLE mining_route_revision DROP COLUMN approved_at;
ALTER TABLE mining_route_revision DROP COLUMN approved_by;
ALTER TABLE mining_route_revision DROP COLUMN approved_report_id;
ALTER TABLE mining_route_revision DROP CONSTRAINT mining_route_revision_status_check;
ALTER TABLE mining_route_revision
  ADD CONSTRAINT mining_route_revision_status_check CHECK (status = 'DRAFT');
SELECT app.apply_tenant_rls('mining_route_revision', 'SELECT, INSERT');
"""


def upgrade() -> None:
    run_sql(UPGRADE)


def downgrade() -> None:
    guard_destructive()
    run_sql(DOWNGRADE)
