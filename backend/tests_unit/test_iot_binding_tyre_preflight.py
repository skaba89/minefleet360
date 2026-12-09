from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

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
