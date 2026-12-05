"""Validate server-resolved equipment scope before preparing telemetry.

This pure guard does not authenticate a device or grant database access.
"""

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True)
class EquipmentScope:
    tenant_id: UUID
    gateway_id: UUID
    site_id: UUID
    source_kind: str
    status: str


def validate_equipment_scope(gateway: EquipmentScope, sensor: EquipmentScope) -> None:
    if (
        gateway.tenant_id != sensor.tenant_id
        or gateway.gateway_id != sensor.gateway_id
        or gateway.site_id != sensor.site_id
        or gateway.source_kind != sensor.source_kind
    ):
        raise ValueError("equipment scope mismatch")
    if gateway.status != "REGISTERED" or sensor.status != "REGISTERED":
        raise ValueError("equipment is not registered")
    if gateway.source_kind not in {"PHYSICAL", "SIMULATED"}:
        raise ValueError("invalid equipment provenance")
