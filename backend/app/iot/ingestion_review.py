"""Internal transaction composition, not a public ingestion endpoint.

The caller supplies trusted tenant routing and approved site-specific limits and
commits or rolls back the entire transaction; the per-credential rate limit is
applied by ingest_wheel_event.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iot.measurement_storage import StorageDecision
from app.iot.measurements import WheelMeasurement
from app.iot.models import IoTWheelMeasurement
from app.iot.review_storage import persist_review_events
from app.iot.wheel_ingestion_service import ingest_wheel_event
from app.iot.wheel_review_rules import ReviewLimits


def ingest_and_review(
    db: Session,
    *,
    tenant_id: UUID,
    credential_id: UUID,
    secret: str,
    sensor_id: UUID,
    measurement: WheelMeasurement,
    received_at: datetime,
    future_tolerance: timedelta,
    maximum_age: timedelta,
    limits: ReviewLimits,
) -> tuple[StorageDecision, UUID, tuple[str, ...]] | None:
    result = ingest_wheel_event(
        db,
        tenant_id=tenant_id,
        credential_id=credential_id,
        secret=secret,
        sensor_id=sensor_id,
        measurement=measurement,
        received_at=received_at,
        future_tolerance=future_tolerance,
        maximum_age=maximum_age,
    )
    if result is None:
        return None
    decision, measurement_id = result
    if decision != "NEW":
        return decision, measurement_id, ()
    stored = db.scalar(
        select(IoTWheelMeasurement).where(
            IoTWheelMeasurement.tenant_id == tenant_id,
            IoTWheelMeasurement.measurement_id == measurement_id,
        )
    )
    if stored is None:
        raise RuntimeError("new observation missing in transaction")
    codes = persist_review_events(
        db,
        tenant_id=tenant_id,
        site_id=stored.site_id,
        measurement_id=measurement_id,
        limits=limits,
        evaluated_at=received_at,
        maximum_age=maximum_age,
        future_tolerance=future_tolerance,
    )
    return decision, measurement_id, codes
