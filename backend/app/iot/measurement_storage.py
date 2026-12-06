"""Internal persistence primitive for authorized wheel telemetry.

Caller must resolve the sensor from authenticated equipment, enforce authorization,
validate the event, and establish tenant context. No commit or endpoint here.
"""

from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.iot.measurement_ingestion import PreparedMeasurement
from app.iot.models import IoTSensor, IoTWheelMeasurement

StorageDecision = Literal["NEW", "REPLAY", "CONFLICT"]


def store_measurement(
    db: Session, event: PreparedMeasurement, sensor: IoTSensor
) -> tuple[StorageDecision, UUID]:
    """Insert once; preserve the first row even for a conflicting replay."""
    if (
        event.tenant_id != sensor.tenant_id
        or event.sensor_id != sensor.sensor_id
        or event.sensor_kind != sensor.sensor_kind
        or sensor.status != "REGISTERED"
    ):
        raise ValueError("measurement sensor scope mismatch")
    statement = (
        insert(IoTWheelMeasurement)
        .values(
            tenant_id=event.tenant_id,
            sensor_id=event.sensor_id,
            site_id=sensor.site_id,
            source_kind=sensor.source_kind,
            sensor_kind=sensor.sensor_kind,
            external_event_id=event.external_event_id,
            digest=event.digest,
            measured_at=event.measured_at,
            received_at=event.received_at,
            pressure_kpa=event.pressure_kpa,
            temperature_c=event.temperature_c,
            wheel_loose=event.wheel_loose,
        )
        .on_conflict_do_nothing(constraint="uq_iot_wheel_event")
        .returning(IoTWheelMeasurement.measurement_id)
    )
    inserted = db.scalar(statement)
    if inserted is not None:
        return "NEW", inserted
    existing = db.scalars(
        select(IoTWheelMeasurement).where(
            IoTWheelMeasurement.tenant_id == event.tenant_id,
            IoTWheelMeasurement.sensor_id == event.sensor_id,
            IoTWheelMeasurement.external_event_id == event.external_event_id,
        )
    ).one()
    decision: StorageDecision = "REPLAY" if existing.digest == event.digest else "CONFLICT"
    return decision, existing.measurement_id
