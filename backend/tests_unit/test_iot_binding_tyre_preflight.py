from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.iot.binding_conflicts import has_binding_conflict


def test_preflight_includes_tyre() -> None:
    db = Mock()
    db.scalar.return_value = True
    tyre = uuid4()
    assert has_binding_conflict(
        db,
        tenant_id=uuid4(),
        sensor_id=uuid4(),
        vehicle_id=uuid4(),
        position_code="FL",
        start=datetime(2026, 12, 9, tzinfo=UTC),
        end=None,
        tyre_id=tyre,
    )
    statement, params = db.scalar.call_args.args
    assert params["tyre"] == tyre
    assert "tyre_id = CAST(:tyre AS uuid)" in str(statement)


def test_invalid_window_never_queries_database() -> None:
    db = Mock()
    instant = datetime(2026, 12, 10, tzinfo=UTC)
    with pytest.raises(ValueError, match="invalid binding interval"):
        has_binding_conflict(
            db,
            tenant_id=uuid4(),
            sensor_id=uuid4(),
            vehicle_id=uuid4(),
            position_code="FL",
            start=instant,
            end=instant,
        )
    db.scalar.assert_not_called()
