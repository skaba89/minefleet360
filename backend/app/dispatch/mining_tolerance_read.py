"""Read access to survey tolerance qualifications for the readiness loop.

The HTTP surface of the qualification lifecycle (Phase 11) needs a site listing
so a surveyor can reference an APPROVED qualification when recording a report.
The listing stays historical: every status is shown newest first, retired rows
included, because existing reports keep their historical binding.
"""

from dataclasses import dataclass
from datetime import date, datetime
from uuid import UUID

from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError


@dataclass(frozen=True)
class QualificationSummary:
    qualification_id: UUID
    status: str
    tolerance_m: float
    survey_source: str
    measurement_method: str
    instrument_precision_m: float
    surveyed_on: date
    responsible_user_id: UUID
    referential_version: str
    justification: str
    proposed_by: UUID
    approved_by: UUID | None
    created_at: datetime
    approved_at: datetime | None
    retired_at: datetime | None


@dataclass(frozen=True)
class SurveyorSummary:
    user_account_id: UUID
    display_name: str


def _require_site_read(auth: Authorized, site_id: UUID, limit: int) -> None:
    """Garde commune des lectures readiness du site : permission, limite, existence."""
    scope = evaluate(auth.principal, "dispatch.readiness.read")
    if auth.principal.tenant_kind != "CUSTOMER" or scope is None:
        raise AppError("PERMISSION_DENIED")
    if not scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    if auth.principal.mfa_enrollment_pending:
        raise AppError("MFA_ENROLLMENT_REQUIRED")
    if not 1 <= limit <= 100:
        raise AppError("VALIDATION_ERROR")
    site_exists = auth.db.execute(
        text("SELECT 1 FROM site WHERE tenant_id = :tenant AND site_id = :site"),
        {"tenant": auth.tenant_id, "site": site_id},
    ).scalar()
    if site_exists is None:
        # Un site d'un autre tenant est indiscernable d'un identifiant inexistant (isolation ST-02).
        raise AppError("NOT_FOUND")


def list_site_qualifications(
    auth: Authorized,
    *,
    site_id: UUID,
    limit: int = 50,
) -> list[QualificationSummary]:
    """Qualifications of one site, newest first, every lifecycle status included."""
    _require_site_read(auth, site_id, limit)
    rows = auth.db.execute(
        text(
            """
            SELECT qualification_id, status, tolerance_m, survey_source, measurement_method,
                   instrument_precision_m, surveyed_on, responsible_user_id, referential_version,
                   justification, proposed_by, approved_by, created_at, approved_at, retired_at
            FROM mining_tolerance_qualification
            WHERE tenant_id = :tenant AND site_id = :site
            ORDER BY created_at DESC, qualification_id DESC
            LIMIT :limit
            """
        ),
        {"tenant": auth.tenant_id, "site": site_id, "limit": limit},
    ).all()
    return [
        QualificationSummary(
            qualification_id=row.qualification_id,
            status=row.status,
            tolerance_m=row.tolerance_m,
            survey_source=row.survey_source,
            measurement_method=row.measurement_method,
            instrument_precision_m=row.instrument_precision_m,
            surveyed_on=row.surveyed_on,
            responsible_user_id=row.responsible_user_id,
            referential_version=row.referential_version,
            justification=row.justification,
            proposed_by=row.proposed_by,
            approved_by=row.approved_by,
            created_at=row.created_at,
            approved_at=row.approved_at,
            retired_at=row.retired_at,
        )
        for row in rows
    ]


def list_site_surveyors(
    auth: Authorized,
    *,
    site_id: UUID,
    limit: int = 100,
) -> list[SurveyorSummary]:
    """Active users of the tenant: the responsible-surveyor picker of the
    qualification propose form. Same readiness.read gate; no role filter, any
    active colleague can be named responsible for a survey."""
    _require_site_read(auth, site_id, limit)
    rows = auth.db.execute(
        text(
            """
            SELECT user_account_id, display_name
            FROM user_account
            WHERE tenant_id = :tenant AND status = 'ACTIVE'
            ORDER BY display_name, user_account_id
            LIMIT :limit
            """
        ),
        {"tenant": auth.tenant_id, "limit": limit},
    ).all()
    return [
        SurveyorSummary(user_account_id=row.user_account_id, display_name=row.display_name) for row in rows
    ]
