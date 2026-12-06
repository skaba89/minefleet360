"""Exercise scoped gateway authentication on PostgreSQL, not a mocked session."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db import new_session
from app.iot.machine_auth import authenticate_gateway
from app.iot.machine_credentials import issue_machine_credential
from app.iot.models import IoTGateway, IoTGatewayCredential, IoTManufacturer
from tests.conftest import Api


def test_machine_authentication_scope(api: Api) -> None:
    first = api.tenant()
    second = api.tenant()
    now = datetime.now(UTC)
    secret, verifier = issue_machine_credential()
    wrong_secret, _ = issue_machine_credential()
    with new_session() as db:
        db.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(first.tenant_id)})
        manufacturer = IoTManufacturer(tenant_id=first.tenant_id, name="Machine auth OEM")
        db.add(manufacturer)
        db.flush()
        gateway = IoTGateway(
            tenant_id=first.tenant_id,
            site_id=first.sites["S1"],
            manufacturer_id=manufacturer.manufacturer_id,
            external_id="auth-gateway",
            model="Test",
            source_kind="PHYSICAL",
        )
        db.add(gateway)
        db.flush()
        credential = IoTGatewayCredential(
            tenant_id=first.tenant_id,
            gateway_id=gateway.gateway_id,
            site_id=gateway.site_id,
            source_kind="PHYSICAL",
            verifier=verifier,
            created_at=now,
            expires_at=now + timedelta(hours=1),
        )
        db.add(credential)
        db.flush()
        args = {
            "tenant_id": first.tenant_id,
            "credential_id": credential.credential_id,
            "secret": secret,
            "now": now,
        }
        assert authenticate_gateway(db, **args) is gateway
        assert authenticate_gateway(db, **{**args, "secret": wrong_secret}) is None
        assert authenticate_gateway(db, **{**args, "credential_id": uuid4()}) is None
        assert authenticate_gateway(db, **{**args, "now": now + timedelta(hours=1)}) is None
        assert authenticate_gateway(db, **{**args, "tenant_id": second.tenant_id}) is None
        db.execute(
            text("INSERT INTO iot_credential_revocation (tenant_id, credential_id) VALUES (:t, :c)"),
            {"t": first.tenant_id, "c": credential.credential_id},
        )
        assert authenticate_gateway(db, **args) is None
        for statement in (
            "UPDATE iot_credential_revocation SET revoked_at = now()",
            "DELETE FROM iot_credential_revocation",
        ):
            with pytest.raises(DBAPIError) as error, db.begin_nested():
                db.execute(text(statement))
            assert getattr(error.value.orig, "sqlstate", None) == "42501"
        assert authenticate_gateway(db, **args) is None
        db.rollback()
