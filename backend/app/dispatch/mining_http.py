"""HTTP exposure of readiness reports, review decisions and draft route preview.

Read endpoints serve the immutable historical evidence and the advisory
topology preview; decision endpoints stage rejection or approval. Every
authorization rule beyond the coarse permission gate lives in the services
(stage-matching role, four eyes, current tolerance qualification, evidence
integrity, transactional pinning, site ownership): the HTTP layer only
translates the contract.
"""

import uuid
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.dispatch.mining_preview import preview_draft_route
from app.dispatch.mining_profile_approval import (
    approve_vehicle_profile as approve_profile_service,
)
from app.dispatch.mining_profile_schemas import (
    VehicleProfileApprovalIn,
    VehicleProfileApprovalOut,
)
from app.dispatch.mining_publication_service import publish_mining_revision as publish_revision_service
from app.dispatch.mining_report_read import (
    get_readiness_report as get_report,
)
from app.dispatch.mining_report_read import (
    get_site_revision,
    list_site_revisions,
)
from app.dispatch.mining_report_read import (
    list_readiness_reports as list_reports,
)
from app.dispatch.mining_report_schemas import (
    ReadinessDecisionOut,
    ReadinessReportCreate,
    ReadinessReportDetailOut,
    ReadinessReportPageOut,
    ReadinessReviewCreate,
    ReadinessReviewHistoryOut,
    ReadinessRevisionOut,
    RoutePreviewOut,
)
from app.dispatch.mining_report_service import record_draft_readiness
from app.dispatch.mining_review_read import HistoricalDecision, load_review_history
from app.dispatch.mining_review_service import (
    approve_readiness_report as approve_service,
)
from app.dispatch.mining_review_service import (
    reject_readiness_report as reject_service,
)
from app.dispatch.mining_tolerance_read import list_site_qualifications, list_site_surveyors
from app.dispatch.mining_tolerance_schemas import (
    SurveyorOut,
    ToleranceQualificationCreated,
    ToleranceQualificationDecisionOut,
    ToleranceQualificationOut,
    ToleranceQualificationPropose,
)
from app.dispatch.mining_tolerance_service import (
    approve_tolerance_qualification as approve_qualification_service,
)
from app.dispatch.mining_tolerance_service import (
    propose_tolerance_qualification as propose_qualification_service,
)
from app.dispatch.mining_tolerance_service import (
    retire_tolerance_qualification as retire_qualification_service,
)
from app.dispatch.mining_vehicle_profile_read import resolve_vehicle_profile

router = APIRouter(tags=["dispatch"], route_class=SecuredRoute)

ReadinessRead = Annotated[Authorized, Depends(Require("dispatch.readiness.read"))]
ReadinessRecord = Annotated[Authorized, Depends(Require("dispatch.readiness.record"))]
ReadinessReject = Annotated[Authorized, Depends(Require("dispatch.readiness.reject"))]
ReadinessApprove = Annotated[Authorized, Depends(Require("dispatch.readiness.approve"))]
ReadinessPublish = Annotated[Authorized, Depends(Require("dispatch.readiness.publish"))]


@router.get(
    "/sites/{site_id}/mining/revisions",
    response_model=list[ReadinessRevisionOut],
)
def list_mining_revisions(
    site_id: uuid.UUID,
    auth: ReadinessRead,
    limit: int = 50,
) -> list[ReadinessRevisionOut]:
    """Survey revisions of one site, newest first; the UI picks one to browse its reports."""
    return [
        ReadinessRevisionOut.from_revision(revision)
        for revision in list_site_revisions(auth, site_id=site_id, limit=limit)
    ]


@router.post(
    "/sites/{site_id}/mining/tolerance-qualifications",
    status_code=201,
    response_model=ToleranceQualificationCreated,
)
def propose_mining_tolerance_qualification(
    site_id: uuid.UUID,
    body: ToleranceQualificationPropose,
    auth: ReadinessRecord,
) -> ToleranceQualificationCreated:
    """Stage a PROPOSED survey tolerance qualification; an independent approver
    records the approval afterwards (four eyes, service-enforced)."""
    qualification_id = propose_qualification_service(
        auth,
        site_id=site_id,
        tolerance_m=body.tolerance_m,
        survey_source=body.survey_source,
        measurement_method=body.measurement_method,
        instrument_precision_m=body.instrument_precision_m,
        surveyed_on=body.surveyed_on,
        referential_version=body.referential_version,
        justification=body.justification,
        responsible_user_id=body.responsible_user_id,
    )
    auth.db.commit()  # the qualification service stages in the caller's transaction; the route is the caller
    return ToleranceQualificationCreated(qualification_id=qualification_id, status="PROPOSED")


@router.get(
    "/sites/{site_id}/mining/tolerance-qualifications",
    response_model=list[ToleranceQualificationOut],
)
def list_mining_tolerance_qualifications(
    site_id: uuid.UUID,
    auth: ReadinessRead,
    limit: int = 50,
) -> list[ToleranceQualificationOut]:
    """Qualifications of one site, newest first, every lifecycle status included:
    a report may only reference an APPROVED one, but history stays visible."""
    return [
        ToleranceQualificationOut.from_summary(summary)
        for summary in list_site_qualifications(auth, site_id=site_id, limit=limit)
    ]


@router.get(
    "/sites/{site_id}/mining/surveyors",
    response_model=list[SurveyorOut],
)
def list_mining_surveyors(
    site_id: uuid.UUID,
    auth: ReadinessRead,
    limit: int = 100,
) -> list[SurveyorOut]:
    """Active users of the tenant, the responsible-surveyor picker of the
    qualification propose form; the service re-validates the chosen id."""
    return [
        SurveyorOut(user_account_id=s.user_account_id, display_name=s.display_name)
        for s in list_site_surveyors(auth, site_id=site_id, limit=limit)
    ]


@router.post(
    "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/approve",
    response_model=ToleranceQualificationDecisionOut,
)
def approve_mining_tolerance_qualification(
    site_id: uuid.UUID,
    qualification_id: uuid.UUID,
    auth: ReadinessApprove,
) -> ToleranceQualificationDecisionOut:
    """Approve a PROPOSED qualification; independence from proposer and
    responsible surveyor is enforced by the service (SELF_APPROVAL_FORBIDDEN)."""
    approved = approve_qualification_service(auth, site_id=site_id, qualification_id=qualification_id)
    auth.db.commit()  # the qualification service stages in the caller's transaction; the route is the caller
    return ToleranceQualificationDecisionOut(qualification_id=approved, status="APPROVED")


@router.post(
    "/sites/{site_id}/mining/tolerance-qualifications/{qualification_id}/retire",
    response_model=ToleranceQualificationDecisionOut,
)
def retire_mining_tolerance_qualification(
    site_id: uuid.UUID,
    qualification_id: uuid.UUID,
    auth: ReadinessRecord,
) -> ToleranceQualificationDecisionOut:
    """Retire a qualification: history keeps its bindings, new reports must
    reference another qualification (service-enforced)."""
    retired = retire_qualification_service(auth, site_id=site_id, qualification_id=qualification_id)
    auth.db.commit()  # the qualification service stages in the caller's transaction; the route is the caller
    return ToleranceQualificationDecisionOut(qualification_id=retired, status="RETIRED")


@router.post(
    "/sites/{site_id}/mining/vehicles/{vehicle_id}/profiles/{version}/approve",
    response_model=VehicleProfileApprovalOut,
)
def approve_mining_vehicle_profile(
    site_id: uuid.UUID,
    vehicle_id: uuid.UUID,
    version: int,
    body: VehicleProfileApprovalIn,
    auth: ReadinessApprove,
) -> VehicleProfileApprovalOut:
    """First approval records the primary approver on the DRAFT profile (pending
    counter-signature); an independent approver completes the four-eyes approval.
    Documentation only: never an operational authorization, never GPS snapping."""
    profile_id, status = approve_profile_service(
        auth,
        site_id=site_id,
        vehicle_id=vehicle_id,
        version=version,
        justification=body.justification,
        effective_until=body.effective_until,
    )
    auth.db.commit()  # the approval service stages in the caller's transaction; the route is the caller
    return VehicleProfileApprovalOut(
        profile_id=profile_id, vehicle_id=vehicle_id, version=version, status=status
    )


@router.get(
    "/sites/{site_id}/mining/revisions/{revision_id}/route-preview",
    response_model=RoutePreviewOut,
)
def preview_mining_route(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    auth: ReadinessRead,
    origin_id: uuid.UUID,
    destination_id: uuid.UUID,
    departure: datetime,
    horizon: datetime,
    vehicle_id: uuid.UUID | None = None,
) -> RoutePreviewOut:
    """Advisory preview over the draft survey: closures applied, optionally the
    road restrictions evaluated against the resolved technical profile of a
    vehicle parked at this site. Never a vehicle authorization, never GPS
    snapping. An absent or too-long path is an explicit unavailable result,
    never a partial itinerary."""
    if origin_id == destination_id:
        raise AppError("VALIDATION_ERROR")
    if departure.tzinfo is None or horizon.tzinfo is None:
        raise AppError("VALIDATION_ERROR")
    if not (timedelta(0) < horizon - departure <= timedelta(days=92)):
        raise AppError("VALIDATION_ERROR")
    vehicle = (
        resolve_vehicle_profile(auth, site_id=site_id, vehicle_id=vehicle_id)
        if vehicle_id is not None
        else None
    )
    route = preview_draft_route(
        auth,
        site_id=site_id,
        revision_id=revision_id,
        origin_id=origin_id,
        destination_id=destination_id,
        departure=departure,
        horizon=horizon,
        vehicle=vehicle,
    )
    if route is None:
        return RoutePreviewOut(found=False, nodes=[], segment_ids=[], distance_m=None, duration_seconds=None)
    return RoutePreviewOut(
        found=True,
        nodes=list(route.nodes),
        segment_ids=list(route.segment_ids),
        distance_m=route.distance_m,
        duration_seconds=route.duration_seconds,
    )


@router.post(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports",
    status_code=201,
    response_model=ReadinessReportDetailOut,
)
def record_readiness_report(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    body: ReadinessReportCreate,
    auth: ReadinessRecord,
) -> ReadinessReportDetailOut:
    """Record one immutable snapshot of the draft graph at the survey tolerance."""
    recorded = record_draft_readiness(
        auth,
        site_id=site_id,
        revision_id=revision_id,
        tolerance_m=body.tolerance_m,
        tolerance_qualification_id=body.tolerance_qualification_id,
    )
    report = get_report(auth, site_id=site_id, revision_id=revision_id, report_id=recorded.report_id)
    auth.db.commit()  # the record service stages in the caller's transaction; the route is the caller
    return ReadinessReportDetailOut.from_report(report)


@router.get(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports",
    response_model=ReadinessReportPageOut,
)
def list_readiness_reports(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    auth: ReadinessRead,
    limit: int = 50,
    before: uuid.UUID | None = None,
) -> ReadinessReportPageOut:
    """Newest-first historical reports; opaque cursor pagination inside scope."""
    summaries, cursor = list_reports(
        auth, site_id=site_id, revision_id=revision_id, limit=limit, before=before
    )
    return ReadinessReportPageOut.from_page(summaries, cursor)


@router.get(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}",
    response_model=ReadinessReportDetailOut,
)
def get_readiness_report(
    site_id: uuid.UUID, revision_id: uuid.UUID, report_id: uuid.UUID, auth: ReadinessRead
) -> ReadinessReportDetailOut:
    report = get_report(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    return ReadinessReportDetailOut.from_report(report)


@router.get(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/review",
    response_model=ReadinessReviewHistoryOut,
)
def get_review_history(
    site_id: uuid.UUID, revision_id: uuid.UUID, report_id: uuid.UUID, auth: ReadinessRead
) -> ReadinessReviewHistoryOut:
    history = load_review_history(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    return ReadinessReviewHistoryOut.from_history(history)


@router.post(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/reject",
    status_code=201,
    response_model=ReadinessDecisionOut,
)
def reject_readiness_report(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    report_id: uuid.UUID,
    body: ReadinessReviewCreate,
    auth: ReadinessReject,
) -> ReadinessDecisionOut:
    decision_id = reject_service(
        auth,
        site_id=site_id,
        revision_id=revision_id,
        report_id=report_id,
        stage=body.stage,
        reason=body.reason,
    )
    staged = _staged_decision(auth, site_id, revision_id, report_id, decision_id)
    auth.db.commit()  # the decision service stages in the caller's transaction; the route is the caller
    return ReadinessDecisionOut.from_decision(report_id, staged)


@router.post(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/approve",
    status_code=201,
    response_model=ReadinessDecisionOut,
)
def approve_readiness_report(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    report_id: uuid.UUID,
    body: ReadinessReviewCreate,
    auth: ReadinessApprove,
) -> ReadinessDecisionOut:
    decision_id = approve_service(
        auth,
        site_id=site_id,
        revision_id=revision_id,
        report_id=report_id,
        stage=body.stage,
        reason=body.reason,
    )
    staged = _staged_decision(auth, site_id, revision_id, report_id, decision_id)
    auth.db.commit()  # the decision service stages in the caller's transaction; the route is the caller
    return ReadinessDecisionOut.from_decision(report_id, staged)


@router.post(
    "/sites/{site_id}/mining/revisions/{revision_id}/readiness-reports/{report_id}/publish",
    response_model=ReadinessRevisionOut,
)
def publish_mining_revision(
    site_id: uuid.UUID,
    revision_id: uuid.UUID,
    report_id: uuid.UUID,
    auth: ReadinessPublish,
) -> ReadinessRevisionOut:
    """Publish one fully reviewed immutable survey. Operational activation is separate."""
    publish_revision_service(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    approved = get_site_revision(auth, site_id=site_id, revision_id=revision_id)
    auth.db.commit()
    return ReadinessRevisionOut.from_revision(approved)


def _staged_decision(
    auth: Authorized, site_id: uuid.UUID, revision_id: uuid.UUID, report_id: uuid.UUID, decision_id: uuid.UUID
) -> HistoricalDecision:
    """Read back the just-staged decision in the caller's transaction."""
    history = load_review_history(auth, site_id=site_id, revision_id=revision_id, report_id=report_id)
    for item in history.decisions:
        if item.decision_id == decision_id:
            return item
    raise AssertionError("staged decision vanished from the same transaction")  # pragma: no cover
