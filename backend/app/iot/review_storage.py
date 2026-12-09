"""Persist review candidates from an authorized stored physical observation.

Caller must establish tenant context and approve the evaluation policy.
No commit, public endpoint, notification or automatic vehicle control.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.iot.models import IoTWheelMeasurement
from app.iot.review_evaluation import evaluate_measurement
from app.iot.wheel_review_rules import ReviewLimits


def persist_review_events(
    db: Session,
    *,
    tenant_id: UUID,
    site_id: UUID,
    measurement_id: UUID,
    limits: ReviewLimits,
    evaluated_at: datetime,
    maximum_age: timedelta,
    future_tolerance: timedelta,
) -> tuple[str, ...]:
    measurement = db.scalar(
        select(IoTWheelMeasurement).where(
            IoTWheelMeasurement.tenant_id == tenant_id,
            IoTWheelMeasurement.site_id == site_id,
            IoTWheelMeasurement.measurement_id == measurement_id,
        )
    )
    if measurement is None:
        raise ValueError("measurement not found in scope")
    codes = evaluate_measurement(
        measurement,
        limits=limits,
        evaluated_at=evaluated_at,
        maximum_age=maximum_age,
        future_tolerance=future_tolerance,
    )
    inserted: list[str] = []
    for code in codes:
        result = db.scalar(
            text(
                "INSERT INTO iot_wheel_review_event "
                "(tenant_id, site_id, measurement_id, review_code, evaluated_at) "
                "VALUES (:tenant, :site, :measurement, :code, :evaluated) "
                "ON CONFLICT (tenant_id, measurement_id, review_code) DO NOTHING "
                "RETURNING review_code"
            ),
            {
                "tenant": tenant_id,
                "site": site_id,
                "measurement": measurement_id,
                "code": code,
                "evaluated": evaluated_at,
            },
        )
        if result is not None:
            inserted.append(code)
    return tuple(inserted)
