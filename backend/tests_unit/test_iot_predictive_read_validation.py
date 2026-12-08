from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.iot.predictive_read import read_physical_observations

NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.mark.parametrize("limit", [0, 1001])
def test_invalid_extraction_limit(limit: int) -> None:
    db = Mock()
    with pytest.raises(ValueError):
        read_physical_observations(
            db, tenant_id=uuid4(), site_id=uuid4(), start=NOW, cutoff=NOW + timedelta(days=1), limit=limit
        )
    db.scalars.assert_not_called()


def test_invalid_extraction_period() -> None:
    db = Mock()
    with pytest.raises(ValueError):
        read_physical_observations(db, tenant_id=uuid4(), site_id=uuid4(), start=NOW, cutoff=NOW)
    db.scalars.assert_not_called()
