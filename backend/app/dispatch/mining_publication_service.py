"""Publish a fully reviewed mining survey as immutable approved evidence."""

from uuid import UUID

from sqlalchemy import text

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.dispatch.mining_readiness_snapshot import inspect_draft_evidence
from app.dispatch.mining_report_read import get_readiness_report
from app.dispatch.mining_review_locks import lock_review_sources
from app.dispatch.mining_review_read import load_review_history
from app.dispatch.mining_tolerance_service import load_qualified_tolerance


def publish_mining_revision(auth: Authorized, *, site_id: UUID, revision_id: UUID, report_id: UUID) -> None:
    """Move one DRAFT revision to APPROVED in the caller's transaction.

    Publication belongs to DIRECTION and is independent from the report author
    and both reviewers. The same source locks and digest verification used by
    review decisions close the race between review, graph mutation and approval.
    APPROVED remains evidence only. Operational activation is a later transition.
    """
    scope = evaluate(auth.principal, "dispatch.readiness.publish")
    if auth.principal.tenant_kind != "CUSTOMER" or scope is None:
        raise AppError("PERMISSION_DENIED")
    if not scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    if "DIRECTION" not in scope.roles_for_site(site_id):
        raise AppError("PERMISSION_DENIED")
    if auth.principal.mfa_enrollment_pending:
        raise AppError("MFA_ENROLLMENT_REQUIRED")
    lock_review_sources(auth, site_id=site_id, revision_id=revision_id)
    revision_status = auth.db.execute(
        text(
            "SELECT status FROM mining_route_revision "
            "WHERE tenant_id = :tenant AND site_id = :site AND revision_id = :revision"
        ),
        {"tenant": auth.tenant_id, "site": site_id, "revision": revision_id},
    ).scalar_one()
    if revision_status != "DRAFT":
        raise AppError("CONFLICT")
    report = get_readiness_report(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    history = load_review_history(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    technical = history.technical_review()
    hse = next((item for item in history.decisions if item.stage == "HSE"), None)
    if (
        report.summary.finding_count != 0
        or technical is None
        or technical.decision != "APPROVED"
        or hse is None
        or hse.decision != "APPROVED"
        or auth.user_id in {report.summary.actor_user_id, technical.actor_user_id, hse.actor_user_id}
        or report.summary.tolerance_qualification_id is None
    ):
        raise AppError("CONFLICT")
    load_qualified_tolerance(
        auth, site_id=site_id, qualification_id=report.summary.tolerance_qualification_id
    )
    evidence = inspect_draft_evidence(
        auth, site_id=site_id, revision_id=revision_id, tolerance_m=report.summary.tolerance_m
    )
    if (evidence.digest_version, evidence.digest) != (
        report.summary.digest_version,
        report.summary.evidence_digest,
    ):
        raise AppError("EVIDENCE_STALE")
    approved = auth.db.execute(
        text(
            """
            UPDATE mining_route_revision
            SET status = 'APPROVED', approved_report_id = :report,
                approved_by = :actor, approved_at = :now
            WHERE tenant_id = :tenant AND site_id = :site AND revision_id = :revision
              AND status = 'DRAFT'
            RETURNING revision_id
            """
        ),
        {
            "tenant": auth.tenant_id,
            "site": site_id,
            "revision": revision_id,
            "report": report_id,
            "actor": auth.user_id,
            "now": auth.clock.now(),
        },
    ).scalar_one_or_none()
    if approved is None:
        raise AppError("CONFLICT")
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        site_id=site_id,
        actor_user_id=auth.user_id,
        action="mining_route_revision.approve",
        entity_type="mining_route_revision",
        entity_id=revision_id,
        after={"status": "APPROVED", "report_id": str(report_id)},
    )
