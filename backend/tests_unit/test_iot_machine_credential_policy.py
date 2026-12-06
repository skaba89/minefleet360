from datetime import UTC, datetime, timedelta

import pytest

from app.iot.machine_credential_policy import credential_is_valid

START = datetime(2026, 12, 6, tzinfo=UTC)
END = START + timedelta(days=1)


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (START - timedelta(microseconds=1), False),
        (START, True),
        (END - timedelta(microseconds=1), True),
        (END, False),
        (END + timedelta(days=1), False),
        (START.replace(tzinfo=None), False),
    ],
)
def test_validity_boundaries(now: datetime, expected: bool) -> None:
    assert credential_is_valid(created_at=START, expires_at=END, revoked_at=None, now=now) is expected


def test_revoked_credentials_never_validate() -> None:
    assert not credential_is_valid(created_at=START, expires_at=END, revoked_at=START, now=START)


def test_naive_expiration_is_rejected() -> None:
    assert not credential_is_valid(
        created_at=START, expires_at=END.replace(tzinfo=None), revoked_at=None, now=START
    )
