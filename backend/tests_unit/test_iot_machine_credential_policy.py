from datetime import UTC, datetime, timedelta

from zoneinfo import ZoneInfo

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


def test_daylight_saving_fold_compares_absolute_instants() -> None:
    zone = ZoneInfo("Europe/Paris")
    start = datetime(2026, 10, 25, 2, 30, tzinfo=zone, fold=0)
    end = datetime(2026, 10, 25, 2, 30, tzinfo=zone, fold=1)
    inside = datetime(2026, 10, 25, 2, 15, tzinfo=zone, fold=1)
    assert credential_is_valid(created_at=start, expires_at=end, revoked_at=None, now=inside)
    assert not credential_is_valid(created_at=start, expires_at=end, revoked_at=None, now=end)
