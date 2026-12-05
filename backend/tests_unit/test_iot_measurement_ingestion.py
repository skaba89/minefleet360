from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from app.iot.measurement_identity import measurement_digest
from app.iot.measurement_ingestion import prepare_measurement
from app.iot.measurements import WheelMeasurement

NOW = datetime(2026, 12, 4, tzinfo=UTC)
TENANT = UUID(int=1)
SENSOR = UUID(int=2)


@pytest.mark.parametrize("registered_kind", ["TPMS", "HUB_TEMPERATURE"])
def test_prepare_uses_registered_kind(registered_kind: str) -> None:
    measurement = WheelMeasurement(
        external_event_id="evt-1",
        measured_at=NOW,
        sensor_kind="TPMS",
        pressure_kpa=800,
    )
    if registered_kind != "TPMS":
        with pytest.raises(ValueError, match="registered sensor"):
            prepare_measurement(
                measurement,
                tenant_id=TENANT,
                sensor_id=SENSOR,
                registered_sensor_kind=registered_kind,
                received_at=NOW,
                future_tolerance=timedelta(seconds=30),
                maximum_age=timedelta(hours=1),
            )
        return
    prepared = prepare_measurement(
        measurement,
        tenant_id=TENANT,
        sensor_id=SENSOR,
        registered_sensor_kind=registered_kind,
        received_at=NOW,
        future_tolerance=timedelta(seconds=30),
        maximum_age=timedelta(hours=1),
    )
    assert prepared.sensor_kind == registered_kind
    assert prepared.tenant_id == TENANT
    assert prepared.sensor_id == SENSOR
    assert prepared.digest == measurement_digest(measurement)
    assert prepared.measured_at == NOW


@pytest.mark.parametrize("loose", [False, True])
def test_prepared_measurement_preserves_values(loose: bool) -> None:
    measurement = WheelMeasurement(
        external_event_id="evt-combined",
        measured_at=NOW,
        sensor_kind="COMBINED",
        pressure_kpa=800,
        temperature_c=0,
        wheel_loose=loose,
    )
    prepared = prepare_measurement(
        measurement,
        tenant_id=TENANT,
        sensor_id=SENSOR,
        registered_sensor_kind="COMBINED",
        received_at=NOW,
        future_tolerance=timedelta(seconds=30),
        maximum_age=timedelta(hours=1),
    )
    assert prepared.pressure_kpa == 800
    assert prepared.temperature_c == 0
    assert prepared.wheel_loose is loose
    assert prepared.external_event_id == "evt-combined"
    assert prepared.received_at == NOW
