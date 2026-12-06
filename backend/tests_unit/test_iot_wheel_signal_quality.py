from datetime import UTC, datetime, timedelta

import pytest

from app.iot.wheel_signal_quality import classify_signal

NOW = datetime(2026, 12, 6, tzinfo=UTC)


@pytest.mark.parametrize(
    ("measurement", "receipt", "expected"),
    [
        (None, NOW, "MISSING"),
        (NOW.replace(tzinfo=None), NOW, "INVALID"),
        (NOW + timedelta(minutes=5), NOW, "INVALID"),
        (NOW - timedelta(minutes=5), NOW, "STALE"),
        (NOW - timedelta(seconds=30), NOW, "RECENT"),
        (NOW - timedelta(minutes=2), NOW, "RECENT"),
    ],
)
def test_signal_quality(
    measurement: datetime | None, receipt: datetime | None, expected: str
) -> None:
    assert (
        classify_signal(
            measurement,
            receipt,
            now=NOW,
            maximum_age=timedelta(minutes=2),
            future_tolerance=timedelta(seconds=30),
        )
        == expected
    )
