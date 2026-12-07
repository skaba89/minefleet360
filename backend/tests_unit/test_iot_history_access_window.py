from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.iot.history_access import authorized_wheel_history

NOW = datetime(2026, 12, 7, tzinfo=UTC)


def test_history_rejects_window_over_31_days() -> None:
    auth = Mock()
    auth.scope.permission = "iot.registry.read"
    auth.scope.tenant_wide = True
    auth.tenant_id = uuid4()
    auth.db.scalar.return_value = uuid4()
    with pytest.raises(AppError) as error:
        authorized_wheel_history(auth, sensor_id=uuid4(), start=NOW - timedelta(days=32), end=NOW)
    assert error.value.code == "VALIDATION_ERROR"
    auth.db.scalars.assert_not_called()


def test_history_accepts_exact_31_day_window() -> None:
    auth = Mock()
    auth.scope.permission = "iot.registry.read"
    auth.scope.tenant_wide = True
    auth.tenant_id = uuid4()
    auth.db.scalar.return_value = uuid4()
    auth.db.scalars.return_value = []
    assert authorized_wheel_history(auth, sensor_id=uuid4(), start=NOW - timedelta(days=31), end=NOW) == []
    auth.db.scalars.assert_called_once()
