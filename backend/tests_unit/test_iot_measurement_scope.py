from dataclasses import replace
from uuid import UUID

import pytest

from app.iot.measurement_scope import EquipmentScope, validate_equipment_scope

SCOPE = EquipmentScope(UUID(int=1), UUID(int=2), UUID(int=3), "PHYSICAL", "REGISTERED")


def test_matching_scope() -> None:
    validate_equipment_scope(SCOPE, SCOPE)


@pytest.mark.parametrize(
    "sensor",
    [
        replace(SCOPE, tenant_id=UUID(int=4)),
        replace(SCOPE, gateway_id=UUID(int=4)),
        replace(SCOPE, site_id=UUID(int=4)),
        replace(SCOPE, source_kind="SIMULATED"),
        replace(SCOPE, status="RETIRED"),
    ],
)
def test_reject_mismatched_sensor(sensor: EquipmentScope) -> None:
    with pytest.raises(ValueError):
        validate_equipment_scope(SCOPE, sensor)


def test_reject_retired_gateway() -> None:
    with pytest.raises(ValueError, match="not registered"):
        validate_equipment_scope(replace(SCOPE, status="RETIRED"), SCOPE)


def test_reject_unknown_provenance() -> None:
    unknown = replace(SCOPE, source_kind="UNKNOWN")
    with pytest.raises(ValueError, match="provenance"):
        validate_equipment_scope(unknown, unknown)
