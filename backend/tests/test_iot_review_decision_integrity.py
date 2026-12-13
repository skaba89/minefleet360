"""P02-B : la base refuse une décision incohérente avec son événement ou son tenant."""

from datetime import UTC, datetime
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import Api
from tests.test_iot_review_decision import _observation

_INSERT = text(
    "INSERT INTO iot_wheel_review_decision (decision_id, tenant_id, site_id, measurement_id, "
    "review_code, action, assignee_user_id, note, actor_user_id, recorded_at) VALUES "
    "(:id, :tenant, :site, :measurement, 'LOW_PRESSURE', :action, :assignee, 'contrôle', :actor, :at)"
)


def _migration():
    path = (
        Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0105_iot_review_decision_integrity.py"
    )
    spec = spec_from_file_location("iot_review_decision_integrity_0105", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_is_additive_and_non_destructive() -> None:
    migration = _migration()
    assert (migration.revision, migration.down_revision) == ("0105", "0104")
    for forbidden in ("UPDATE ", "DELETE FROM", "DROP TABLE", "DROP COLUMN", "TRUNCATE"):
        assert forbidden not in migration.UPGRADE
        assert forbidden not in migration.DOWNGRADE
    assert migration.UPGRADE.count("NOT VALID") == migration.UPGRADE.count("VALIDATE CONSTRAINT") == 3


def _insert(tenant_id: UUID, **values: object) -> None:
    params: dict[str, object] = {"id": uuid4(), "tenant": tenant_id, "at": datetime(2026, 12, 9, tzinfo=UTC)}
    params.update(values)
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        try:
            db.execute(_INSERT, params)
            db.commit()
        finally:
            db.rollback()


def test_decision_site_must_match_review_event_site(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    tenant = world.tenant
    base = {"measurement": world.measurement_id, "assignee": None, "actor": world.local.user_id}
    with pytest.raises(IntegrityError, match="fk_iot_review_decision__event_site"):
        _insert(tenant.tenant_id, site=tenant.sites["S2"], action="QUALIFIED", **base)
    _insert(tenant.tenant_id, site=tenant.sites["S1"], action="QUALIFIED", **base)


def test_decision_people_must_belong_to_the_tenant(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    tenant = world.tenant
    site = tenant.sites["S1"]
    foreign = world.other.admin.user_id
    with pytest.raises(IntegrityError, match="fk_iot_review_decision__actor"):
        _insert(
            tenant.tenant_id,
            site=site,
            measurement=world.measurement_id,
            action="QUALIFIED",
            assignee=None,
            actor=foreign,
        )
    _insert(
        tenant.tenant_id,
        site=site,
        measurement=world.measurement_id,
        action="QUALIFIED",
        assignee=None,
        actor=world.local.user_id,
    )
    with pytest.raises(IntegrityError, match="fk_iot_review_decision__assignee"):
        _insert(
            tenant.tenant_id,
            site=site,
            measurement=world.measurement_id,
            action="ASSIGNED",
            assignee=foreign,
            actor=world.local.user_id,
        )
