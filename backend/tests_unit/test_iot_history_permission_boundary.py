from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.iot.history_access import authorized_wheel_history


def test_history_rejects_unrelated_permission_before_database_access() -> None:
    auth = Mock()
    auth.scope.permission = "fleet.vehicle.read"
    now = datetime(2026, 12, 7, tzinfo=UTC)
    with pytest.raises(AppError) as error:
        authorized_wheel_history(auth, sensor_id=uuid4(), start=now - timedelta(days=1), end=now)
    assert error.value.code == "PERMISSION_DENIED"
    auth.db.scalar.assert_not_called()
    auth.db.scalars.assert_not_called()
