"""Administration des identifiants machine des passerelles IoT."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Response

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.iot import credential_service as service
from app.iot.credential_schemas import CredentialCreate, CredentialIssued, CredentialOut

router = APIRouter(prefix="/iot/gateways/{gateway_id}/credentials", tags=["iot"], route_class=SecuredRoute)
Manage = Annotated[Authorized, Depends(Require("iot.credential.manage"))]


@router.get("", response_model=list[CredentialOut])
def list_credentials(gateway_id: UUID, auth: Manage) -> list[CredentialOut]:
    return service.list_credentials(auth, gateway_id)


@router.post("", status_code=201, response_model=CredentialIssued)
def issue_credential(gateway_id: UUID, body: CredentialCreate, auth: Manage) -> CredentialIssued:
    return service.issue_credential(auth, gateway_id, body)


@router.post("/{credential_id}/revoke", status_code=204)
def revoke_credential(gateway_id: UUID, credential_id: UUID, auth: Manage) -> Response:
    service.revoke_credential(auth, gateway_id, credential_id)
    return Response(status_code=204)
