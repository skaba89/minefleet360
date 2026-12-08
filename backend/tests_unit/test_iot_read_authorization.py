from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.core.errors import AppError
from app.iot.binding_read import read_effective_bindings
from app.iot.review_read import read_review_events

NOW = datetime(2026, 12, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    "permission,expected", [("fleet.read", "PERMISSION_DENIED"), ("iot.registry.read", "NOT_FOUND")]
)
def test_denied_reads_do_not_query_database(permission: str, expected: str) -> None:
    auth = Mock()
    auth.scope.permission = permission
    auth.scope.tenant_wide = False
    auth.scope.site_ids = frozenset()
    site_id = uuid4()
    with pytest.raises(AppError) as binding_error:
        read_effective_bindings(auth, site_id=site_id, instant=NOW)
    assert binding_error.value.code == expected
    with pytest.raises(AppError) as review_error:
        read_review_events(auth, site_id=site_id, start=NOW, end=NOW + timedelta(hours=1))
    assert review_error.value.code == expected
    auth.db.execute.assert_not_called()
