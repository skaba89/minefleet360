from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.iot.measurement_ingestion import PreparedMeasurement
from app.iot.measurement_replay import classify_replay

NOW = datetime(2026, 12, 4, tzinfo=UTC)
EVENT = PreparedMeasurement(
    tenant_id=UUID(int=1),
    sensor_id=UUID(int=2),
    external_event_id="evt-1",
    measured_at=NOW,
    received_at=NOW,
    digest="a" * 64,
    pressure_kpa=800,
)


def test_new_event() -> None:
    assert classify_replay(EVENT, None) == "NEW"


def test_identical_event_with_later_receipt() -> None:
    replay = replace(EVENT, received_at=NOW + timedelta(seconds=5))
    assert classify_replay(replay, EVENT) == "REPLAY"


def test_conflicting_event() -> None:
    conflicting = replace(EVENT, digest="b" * 64, pressure_kpa=810)
    assert classify_replay(conflicting, EVENT) == "CONFLICT"


@pytest.mark.parametrize(
    "other",
    [
        replace(EVENT, tenant_id=UUID(int=3)),
        replace(EVENT, sensor_id=UUID(int=4)),
        replace(EVENT, external_event_id="evt-2"),
    ],
)
def test_refuse_mismatched_identity(other: PreparedMeasurement) -> None:
    with pytest.raises(ValueError, match="identity does not match"):
        classify_replay(EVENT, other)
