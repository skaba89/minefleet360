"""Cycle de vie des identifiants de passerelle : émission, rotation par recouvrement, révocation.

Seule l'empreinte du secret est stockée ; le jeton complet n'est renvoyé qu'à l'émission.
Rotation : émettre un second identifiant, reconfigurer la passerelle, révoquer le premier.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import ColumnElement, func, select, text
from sqlalchemy.dialects.postgresql import insert

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.iot.credential_schemas import CredentialCreate, CredentialIssued, CredentialOut
from app.iot.machine_credentials import issue_machine_credential
from app.iot.models import IoTCredentialRevocation, IoTGateway, IoTGatewayCredential
from app.iot.service import require_customer, require_provisioning
from app.organization.contracts import active_site_in_scope

# Un identifiant en service et son remplaçant pendant la rotation.
MAX_USABLE_CREDENTIALS = 2
LIST_LIMIT = 100


def _gateway(auth: Authorized, gateway_id: UUID) -> IoTGateway:
    gateway = auth.db.scalar(
        select(IoTGateway).where(IoTGateway.tenant_id == auth.tenant_id, IoTGateway.gateway_id == gateway_id)
    )
    if gateway is None or not auth.scope.covers_site(gateway.site_id):
        raise AppError("NOT_FOUND")
    return gateway


_REVOKED_AT: ColumnElement[datetime | None] = func.coalesce(
    IoTCredentialRevocation.revoked_at, IoTGatewayCredential.revoked_at
)
_REVOCATION_JOIN = (IoTCredentialRevocation.tenant_id == IoTGatewayCredential.tenant_id) & (
    IoTCredentialRevocation.credential_id == IoTGatewayCredential.credential_id
)


def _usable_count(auth: Authorized, gateway_id: UUID) -> int:
    query = (
        select(func.count(IoTGatewayCredential.credential_id))
        .outerjoin(IoTCredentialRevocation, _REVOCATION_JOIN)
        .where(
            IoTGatewayCredential.tenant_id == auth.tenant_id,
            IoTGatewayCredential.gateway_id == gateway_id,
            IoTGatewayCredential.expires_at > auth.clock.now(),
            _REVOKED_AT.is_(None),
        )
    )
    return auth.db.scalar(query) or 0


def list_credentials(auth: Authorized, gateway_id: UUID) -> list[CredentialOut]:
    """Les plus récents d'abord, bornés ; le plafond d'émission ne dépend pas de cette liste."""
    gateway = _gateway(auth, gateway_id)
    now = auth.clock.now()
    rows = auth.db.execute(
        select(IoTGatewayCredential, _REVOKED_AT)
        .outerjoin(IoTCredentialRevocation, _REVOCATION_JOIN)
        .where(
            IoTGatewayCredential.tenant_id == auth.tenant_id,
            IoTGatewayCredential.gateway_id == gateway.gateway_id,
        )
        .order_by(IoTGatewayCredential.created_at.desc(), IoTGatewayCredential.credential_id)
        .limit(LIST_LIMIT)
    )
    return [
        CredentialOut(
            credential_id=credential.credential_id,
            created_at=credential.created_at,
            expires_at=credential.expires_at,
            revoked_at=revoked_at,
            status="REVOKED" if revoked_at else "EXPIRED" if credential.expires_at <= now else "USABLE",
        )
        for credential, revoked_at in rows
    ]


def _audit(auth: Authorized, action: str, gateway: IoTGateway, credential_id: UUID) -> None:
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action=f"iot.credential.{action}",
        entity_type="iot_gateway_credential",
        entity_id=credential_id,
        site_id=gateway.site_id,
    )


def issue_credential(auth: Authorized, gateway_id: UUID, body: CredentialCreate) -> CredentialIssued:
    require_customer(auth)
    gateway = _gateway(auth, gateway_id)
    # Verrou transactionnel par tenant : sérialise aussi le contrôle du nombre d'identifiants.
    require_provisioning(auth)
    if gateway.status != "REGISTERED" or gateway.source_kind != "PHYSICAL":
        raise AppError(
            "CONFLICT", message_fr="Seule une passerelle physique en service reçoit un identifiant machine."
        )
    if active_site_in_scope(auth.db, auth.scope, gateway.site_id) is None:
        raise AppError("CONFLICT", message_fr="Le site de la passerelle n'est pas actif.")
    if _usable_count(auth, gateway.gateway_id) >= MAX_USABLE_CREDENTIALS:
        raise AppError(
            "CONFLICT", message_fr="Deux identifiants sont déjà utilisables : révoquez-en un avant d'émettre."
        )
    secret, verifier = issue_machine_credential()
    now = auth.clock.now()
    credential = IoTGatewayCredential(
        tenant_id=auth.tenant_id,
        gateway_id=gateway.gateway_id,
        site_id=gateway.site_id,
        source_kind=gateway.source_kind,
        verifier=verifier,
        created_at=now,
        expires_at=now + timedelta(days=body.expires_in_days),
    )
    auth.db.add(credential)
    auth.db.flush()
    _audit(auth, "issue", gateway, credential.credential_id)
    result = CredentialIssued(
        credential_id=credential.credential_id,
        expires_at=credential.expires_at,
        token=f"iot_{auth.tenant_id}.{credential.credential_id}.{secret}",
    )
    auth.db.commit()
    return result


def revoke_credential(auth: Authorized, gateway_id: UUID, credential_id: UUID) -> None:
    """Toujours possible, même provisionnement coupé ou passerelle retirée ; rejeu sans effet."""
    gateway = _gateway(auth, gateway_id)
    known = auth.db.scalar(
        select(IoTGatewayCredential.credential_id).where(
            IoTGatewayCredential.tenant_id == auth.tenant_id,
            IoTGatewayCredential.gateway_id == gateway.gateway_id,
            IoTGatewayCredential.credential_id == credential_id,
        )
    )
    if known is None:
        raise AppError("NOT_FOUND")
    inserted = auth.db.scalar(
        insert(IoTCredentialRevocation)
        .values(tenant_id=auth.tenant_id, credential_id=credential_id, revoked_at=text("now()"))
        .on_conflict_do_nothing()
        .returning(IoTCredentialRevocation.credential_id)
    )
    if inserted is not None:
        _audit(auth, "revoke", gateway, credential_id)
    auth.db.commit()
