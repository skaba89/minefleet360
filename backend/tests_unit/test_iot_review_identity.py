from uuid import UUID

import pytest

from app.iot.wheel_review_identity import review_event_identity


def test_review_identity_scope() -> None:
    tenant = UUID(int=1)
    measurement = UUID(int=2)
    identity = review_event_identity(tenant, measurement, "LOW_PRESSURE")
    assert len(identity) == 64
    assert identity == review_event_identity(tenant, measurement, "LOW_PRESSURE")
    assert identity != review_event_identity(UUID(int=3), measurement, "LOW_PRESSURE")
    assert identity != review_event_identity(tenant, UUID(int=4), "LOW_PRESSURE")
    assert identity != review_event_identity(tenant, measurement, "HIGH_PRESSURE")
    with pytest.raises(ValueError):
        review_event_identity(tenant, measurement, "UNKNOWN")
