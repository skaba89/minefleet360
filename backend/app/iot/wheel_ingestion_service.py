"""Compose authenticated wheel ingestion inside an existing tenant transaction.

The caller supplies trusted tenant routing and server receipt time, enforces rate
limits, and commits or rolls back. No HTTP endpoint or context elevation here.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iot.machine_auth import authenticate_gateway
from app.iot.measurement_ingestion import prepare_measurement
from app.iot.measurement_storage import StorageDecision, store_measurement
from app.iot.measurements import WheelMeasurement
from app.iot.models import IoTSensor


def ingest_wheel_event(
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
) -> tuple[StorageDecision, UUID] | None:
    gateway = authenticate_gateway(
        db,
        tenant_id=tenant_id,
        credential_id=credential_id,
        secret=secret,
        now=received_at,
    )
    if gateway is None:
        return None
    sensor = db.scalar(
        select(IoTSensor).where(
            IoTSensor.tenant_id == gateway.tenant_id,
            IoTSensor.gateway_id == gateway.gateway_id,
            IoTSensor.site_id == gateway.site_id,
            IoTSensor.source_kind == gateway.source_kind,
            IoTSensor.sensor_id == sensor_id,
            IoTSensor.status == "REGISTERED",
        )
    )
    if sensor is None:
        return None
    event = prepare_measurement(
        measurement,
        tenant_id=gateway.tenant_id,
        sensor_id=sensor.sensor_id,
        registered_sensor_kind=sensor.sensor_kind,
        received_at=received_at,
        future_tolerance=future_tolerance,
        maximum_age=maximum_age,
    )
    return store_measurement(db, event, sensor)
