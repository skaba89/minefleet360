"""Associations capteur-roue : lecture avec le registre IoT, écriture avec une permission dédiée."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.http import Page, Pagination
from app.iot import binding_service as service
from app.iot.binding_schemas import BindingClose, BindingCreate, BindingOut

router = APIRouter(prefix="/iot/wheel-bindings", tags=["iot"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("iot.registry.read"))]
Manage = Annotated[Authorized, Depends(Require("iot.binding.manage"))]


@router.get("", response_model=Page[BindingOut])
def list_bindings(
    auth: Read,
    page: Pagination,
    sensor_id: UUID | None = None,
    vehicle_id: UUID | None = None,
    at: Annotated[AwareDatetime | None, Query(description="Associations valables à cet instant.")] = None,
) -> Page[BindingOut]:
    return service.list_bindings(auth, page, sensor_id=sensor_id, vehicle_id=vehicle_id, at=at)


@router.post("", status_code=201, response_model=BindingOut)
def open_binding(body: BindingCreate, auth: Manage) -> BindingOut:
    return service.open_binding(auth, body)


@router.post("/{binding_id}/close", response_model=BindingOut)
def close_binding(binding_id: UUID, body: BindingClose, auth: Manage) -> BindingOut:
    return service.close_binding(auth, binding_id, body)
