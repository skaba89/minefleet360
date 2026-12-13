"""Approval lifecycle of the versioned mining vehicle profile; documentation only.

A profile is ingested evidence: the first approval records a primary approver on
the DRAFT row (pending counter-signature), and an independent second approver
completes the four-eyes approval with a dated justification and an optional
expiry. APPROVED never grants an operational authorization — the advisory
resolver only prefers an approved version still inside its validity window.
The service owns the current-state checks; the caller owns commit/rollback.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError


def _bounded(value: str, limit: int) -> str:
    value = value.strip()
    if not 1 <= len(value) <= limit or chr(0) in value:
        raise AppError("VALIDATION_ERROR")
    return value


def _require_approve(auth: Authorized, site_id: UUID) -> None:
    scope = evaluate(auth.principal, "dispatch.readiness.approve")
    if auth.principal.tenant_kind != "CUSTOMER" or scope is None:
        raise AppError("PERMISSION_DENIED")
    if not scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    if auth.principal.mfa_enrollment_pending:
        raise AppError("MFA_ENROLLMENT_REQUIRED")


def approve_vehicle_profile(
    auth: Authorized,
    *,
    site_id: UUID,
    vehicle_id: UUID,
    profile_id: UUID,
    justification: str,
    effective_until: datetime | None,
) -> tuple[UUID, str]:
    """First call records the primary approver (status stays DRAFT); an
    independent second call APPROVES. Returns the profile id and the resulting
    status. Caller owns commit/rollback.

    The approver must operate the vehicle's site (scope covers_site) and stay
    independent from the primary approver. The conditional UPDATE is the
    concurrency guard: a concurrent decision either wins and returns its id, or
    loses and raises CONFLICT.
    """
    _require_approve(auth, site_id)
    justification = _bounded(justification, 500)
    if effective_until is not None and effective_until.tzinfo is None:
        raise AppError("VALIDATION_ERROR")
    parked = auth.db.execute(
        text("SELECT 1 FROM vehicle WHERE tenant_id = :tenant AND vehicle_id = :vehicle AND site_id = :site"),
        {"tenant": auth.tenant_id, "vehicle": vehicle_id, "site": site_id},
    ).scalar_one_or_none()
    if parked is None:
        # Un véhicule d'un autre tenant ou garé ailleurs est un 404/403
        # indistinguable ici : la distinction reste celle du résolveur.
        raise AppError("NOT_FOUND")
    row = auth.db.execute(
        text(
            "SELECT status, approved_by, version FROM mining_vehicle_profile"
            " WHERE tenant_id = :tenant AND vehicle_id = :vehicle AND profile_id = :profile"
        ),
        {"tenant": auth.tenant_id, "vehicle": vehicle_id, "profile": profile_id},
    ).one_or_none()
    if row is None:
        raise AppError("NOT_FOUND")
    if row.status != "DRAFT":
        raise AppError("CONFLICT")
    first = row.approved_by is None
    if not first and auth.user_id == row.approved_by:
        raise AppError("SELF_APPROVAL_FORBIDDEN")
    update = (
        text(
            """
            UPDATE mining_vehicle_profile
            SET approved_by = :actor, justification = :justification
            WHERE tenant_id = :tenant AND vehicle_id = :vehicle AND profile_id = :profile
              AND status = 'DRAFT' AND approved_by IS NULL
            RETURNING profile_id, version
            """
        )
        if first
        else text(
            """
            UPDATE mining_vehicle_profile
            SET approved_by_secondary = :actor, approved_at = now(), status = 'APPROVED',
                justification = :justification, effective_until = :expiry
            WHERE tenant_id = :tenant AND vehicle_id = :vehicle AND profile_id = :profile
              AND status = 'DRAFT' AND approved_by IS NOT NULL AND approved_by <> :actor
            RETURNING profile_id, version
            """
        )
    )
    params = {
        "tenant": auth.tenant_id,
        "vehicle": vehicle_id,
        "profile": profile_id,
        "actor": auth.user_id,
        "justification": justification,
        "expiry": effective_until,
    }
    updated = auth.db.execute(update, params).one_or_none()
    if updated is None:
        raise AppError("CONFLICT")
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        action=("mining_vehicle_profile.first_approval" if first else "mining_vehicle_profile.approve"),
        entity_type="mining_vehicle_profile",
        entity_id=updated.profile_id,
        site_id=site_id,
        actor_user_id=auth.user_id,
        after={
            "vehicle_id": str(vehicle_id),
            "version": updated.version,
            "status": "DRAFT" if first else "APPROVED",
        },
    )
    return updated.profile_id, ("DRAFT" if first else "APPROVED")
