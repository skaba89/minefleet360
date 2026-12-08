from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.iot.binding_read import read_effective_bindings
from app.iot.review_read import read_review_events

NOW = datetime(2026, 12, 8, tzinfo=UTC)


def test_invalid_read_windows_do_not_query_database() -> None:
    auth = Mock()
    auth.scope.permission = "iot.registry.read"
    auth.scope.tenant_wide = True
    site = uuid4()
    with pytest.raises(AppError) as error:
        read_effective_bindings(auth, site_id=site, instant=NOW.replace(tzinfo=None))
    assert error.value.code == "VALIDATION_ERROR"
    with pytest.raises(AppError) as error:
        read_effective_bindings(auth, site_id=site, instant=NOW, limit=501)
    assert error.value.code == "VALIDATION_ERROR"
    with pytest.raises(AppError) as error:
        read_review_events(auth, site_id=site, start=NOW, end=NOW)
    assert error.value.code == "VALIDATION_ERROR"
    with pytest.raises(AppError) as error:
        read_review_events(auth, site_id=site, start=NOW, end=NOW + timedelta(days=1), limit=0)
    assert error.value.code == "VALIDATION_ERROR"
    auth.db.execute.assert_not_called()
