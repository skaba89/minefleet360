"""Internal scoped verification of physical gateway credentials.

The caller must establish the correct tenant RLS context using trusted routing
and keep credentials out of logs. No public endpoint or tenant-context elevation
is provided here. A suspended tenant or a deactivated site refuses authentication,
as for GPS trackers (contrat B44).
"""

import re
from datetime import datetime
from uuid import UUID

from sqlalchemy import exists, select, text
from sqlalchemy.orm import Session

from app.iot.machine_credential_policy import credential_is_valid
from app.iot.machine_credentials import verify_machine_credential
from app.iot.models import IoTGateway, IoTGatewayCredential
from app.organization.models import Site, Tenant


def authenticate_gateway(
    db: Session,
    *,
    tenant_id: UUID,
    credential_id: UUID,
    secret: str,
    now: datetime,
) -> IoTGateway | None:
    if re.fullmatch(r"[A-Za-z0-9_-]{43}", secret) is None or now.utcoffset() is None:
        return None
    result = db.execute(
        select(IoTGateway, IoTGatewayCredential)
        .join(
            IoTGatewayCredential,
            (IoTGatewayCredential.tenant_id == IoTGateway.tenant_id)
            & (IoTGatewayCredential.gateway_id == IoTGateway.gateway_id)
            & (IoTGatewayCredential.site_id == IoTGateway.site_id)
            & (IoTGatewayCredential.source_kind == IoTGateway.source_kind),
        )
        .where(
            IoTGateway.tenant_id == tenant_id,
            IoTGatewayCredential.credential_id == credential_id,
            IoTGateway.status == "REGISTERED",
            IoTGateway.source_kind == "PHYSICAL",
        )
    ).one_or_none()
    if result is None:
        return None
    gateway, credential = result
    revoked = db.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM iot_credential_revocation "
            "WHERE tenant_id = :tenant AND credential_id = :credential)"
        ),
        {"tenant": tenant_id, "credential": credential_id},
    )
    if revoked:
        return None
    if not credential_is_valid(
        created_at=credential.created_at,
        expires_at=credential.expires_at,
        revoked_at=credential.revoked_at,
        now=now,
    ):
        return None
    if not verify_machine_credential(secret, credential.verifier):
        return None
    active_scope = db.scalar(
        select(
            exists().where(Tenant.tenant_id == gateway.tenant_id, Tenant.status == "ACTIVE")
            & exists().where(
                Site.tenant_id == gateway.tenant_id,
                Site.site_id == gateway.site_id,
                Site.status == "ACTIVE",
            )
        )
    )
    if not active_scope:
        return None
    return gateway
