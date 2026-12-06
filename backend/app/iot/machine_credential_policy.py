"""Pure credential validity checks; no authentication or database access."""

from datetime import UTC, datetime


def credential_is_valid(
    *,
    created_at: datetime,
    expires_at: datetime,
    revoked_at: datetime | None,
    now: datetime,
) -> bool:
    instants = (created_at, expires_at, now)
    if any(value.utcoffset() is None for value in instants):
        return False
    if revoked_at is not None:
        return False
    return created_at.astimezone(UTC) <= now.astimezone(UTC) < expires_at.astimezone(UTC)
