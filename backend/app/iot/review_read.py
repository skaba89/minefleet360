"""Internal review ledger read, scoped by existing registry permission."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.core.errors import AppError


def read_review_events(
    auth: Authorized, *, site_id: UUID, start: datetime, end: datetime, limit: int = 100
) -> list[dict[str, object]]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    if not auth.scope.tenant_wide and site_id not in auth.scope.site_ids:
        raise AppError("NOT_FOUND")
    if start.utcoffset() is None or end.utcoffset() is None or start >= end or not 1 <= limit <= 500:
        raise AppError("VALIDATION_ERROR")
    if end.astimezone(UTC) - start.astimezone(UTC) > timedelta(days=31):
        raise AppError("VALIDATION_ERROR")
    rows = auth.db.execute(
        text(
            "SELECT measurement_id, site_id, review_code, evaluated_at "
            "FROM iot_wheel_review_event WHERE tenant_id = :tenant AND site_id = :site "
            "AND evaluated_at >= :start AND evaluated_at < :end "
            "ORDER BY evaluated_at DESC, measurement_id, review_code LIMIT :limit"
        ),
        {"tenant": auth.tenant_id, "site": site_id, "start": start, "end": end, "limit": limit},
    ).mappings()
    return [dict(row) for row in rows]
