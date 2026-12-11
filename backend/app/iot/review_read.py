"""Internal review ledger read, scoped by existing registry permission."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.core.errors import AppError


def read_review_events(
    auth: Authorized,
    *,
    site_id: UUID,
    start: datetime,
    end: datetime,
    limit: int = 100,
    sensor_id: UUID | None = None,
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
            "SELECT e.measurement_id, e.site_id, e.review_code, e.evaluated_at, "
            "m.source_kind, m.sensor_id, m.measured_at "
            "FROM iot_wheel_review_event e JOIN iot_wheel_measurement m "
            "ON m.tenant_id = e.tenant_id AND m.measurement_id = e.measurement_id "
            "AND m.site_id = e.site_id WHERE e.tenant_id = :tenant AND e.site_id = :site "
            "AND m.source_kind = 'PHYSICAL' "
            "AND (CAST(:sensor AS uuid) IS NULL OR m.sensor_id = CAST(:sensor AS uuid)) "
            "AND e.evaluated_at >= :start AND e.evaluated_at < :end "
            "ORDER BY e.evaluated_at DESC, e.measurement_id, e.review_code LIMIT :limit"
        ),
        {
            "tenant": auth.tenant_id,
            "site": site_id,
            "start": start,
            "end": end,
            "limit": limit,
            "sensor": sensor_id,
        },
    ).mappings()
    return [dict(row) for row in rows]
