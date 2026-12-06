from datetime import UTC, datetime, timedelta

import pytest

from app.iot.wheel_signal_quality import classify_signal

NOW = datetime(2026, 12, 6, tzinfo=UTC)


@pytest.mark.parametrize(
    ("measured", "received", "expected"),
    [
        (NOW, None, "MISSING"),
        (NOW, NOW.replace(tzinfo=None), "INVALID"),
        (NOW, NOW - timedelta(seconds=31), "INVALID"),
        (NOW - timedelta(seconds=121), NOW, "STALE"),
        (NOW - timedelta(seconds=120), NOW, "RECENT"),
        (NOW + timedelta(seconds=30), NOW + timedelta(seconds=30), "RECENT"),
        (NOW, NOW + timedelta(seconds=31), "INVALID"),
    ],
)
def test_quality_boundaries(measured: datetime, received: datetime | None, expected: str) -> None:
    assert (
        classify_signal(
            measured,
            received,
            now=NOW,
            maximum_age=timedelta(seconds=120),
            future_tolerance=timedelta(seconds=30),
        )
        == expected
    )
