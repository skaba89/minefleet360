"""Internal effective-dated binding read; no association mutation."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text

from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.organization.contracts import site_in_scope


def read_effective_bindings(
    auth: Authorized, *, site_id: UUID, instant: datetime, limit: int = 100
) -> list[dict[str, object]]:
    if auth.scope.permission != "iot.registry.read":
        raise AppError("PERMISSION_DENIED")
    if not auth.scope.tenant_wide and site_id not in auth.scope.site_ids:
        raise AppError("NOT_FOUND")
    if instant.utcoffset() is None or not 1 <= limit <= 500:
        raise AppError("VALIDATION_ERROR")
    site = site_in_scope(auth.db, auth.scope, site_id)
    if site is None or site.tenant_id != auth.tenant_id:
        raise AppError("NOT_FOUND")
    rows = auth.db.execute(
        text(
            "SELECT binding_id, site_id, sensor_id, vehicle_id, tyre_id, position_code, valid_from, valid_to "
            "FROM iot_wheel_binding WHERE tenant_id = :tenant AND site_id = :site "
            "AND valid_from <= :instant AND (valid_to IS NULL OR valid_to > :instant) "
            "ORDER BY valid_from DESC, binding_id LIMIT :limit"
        ),
        {"tenant": auth.tenant_id, "site": site_id, "instant": instant, "limit": limit},
    ).mappings()
    return [dict(row) for row in rows]
