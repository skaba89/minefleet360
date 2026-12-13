"""Audit d'une écriture métier réussie, dans la transaction de l'appelant (avant son commit)."""

import uuid
from collections.abc import Mapping
from typing import Any

from app.audit.contracts import record
from app.authz.dependencies import Authorized


def record_write(
    auth: Authorized,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID,
    *,
    site_id: uuid.UUID | None = None,
    after: Mapping[str, Any] | None = None,
) -> None:
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        site_id=site_id,
        after=after,
    )
