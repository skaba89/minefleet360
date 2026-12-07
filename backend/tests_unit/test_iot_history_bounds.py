from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.iot.measurement_read import read_wheel_history

NOW = datetime(2026, 12, 7, tzinfo=UTC)


@pytest.mark.parametrize("limit", [0, -1, 501])
def test_history_rejects_unbounded_requests(limit: int) -> None:
    db = Mock()
    with pytest.raises(ValueError):
        read_wheel_history(
            db,
            tenant_id=uuid4(),
            site_ids=(uuid4(),),
            sensor_id=uuid4(),
            start=NOW - timedelta(hours=1),
            end=NOW,
            limit=limit,
        )
    db.scalars.assert_not_called()
