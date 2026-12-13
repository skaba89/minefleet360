"""P01-B : migration 0106 additive, et downgrade refusé s'il détruirait des décisions métier."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import get_args

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from alembic import command
from app.core.config import Settings, get_settings
from app.iot.review_decision import ResolutionCode
from tests.conftest import Api
from tests.test_iot_review_decision import _observation, _post

BACKEND = Path(__file__).resolve().parents[1]


def _migration():
    path = BACKEND / "alembic" / "versions" / "0106_iot_review_reassignment_resolution.py"
    spec = spec_from_file_location("iot_review_reassignment_0106", path)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_is_additive_and_constraints_are_validated() -> None:
    migration = _migration()
    assert (migration.revision, migration.down_revision) == ("0106", "0105")
    for forbidden in ("UPDATE ", "DELETE FROM", "DROP TABLE", "DROP COLUMN", "TRUNCATE", "DISABLE TRIGGER"):
        assert forbidden not in migration.UPGRADE
    # Toutes validées, sauf l'exigence de code de clôture : les clôtures antérieures restent intactes.
    assert migration.UPGRADE.count("NOT VALID") == 6
    assert migration.UPGRADE.count("VALIDATE CONSTRAINT") == 5
    assert "VALIDATE CONSTRAINT ck_iot_review_decision_resolution_required" not in migration.UPGRADE
    # L'unicité des actions simples existe avant la suppression de l'ancienne contrainte.
    assert migration.UPGRADE.index("uq_iot_review_decision_single_action") < migration.UPGRADE.index(
        "DROP CONSTRAINT uq_iot_review_decision_action"
    )
    assert migration.RESOLUTION_CODES == get_args(ResolutionCode)


def _alembic_config() -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    return config


def _state() -> tuple[str, int]:
    engine = create_engine(get_settings().database_url(owner=True))
    try:
        with engine.connect() as connection:
            version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            connection.execute(text("ALTER TABLE iot_wheel_review_decision NO FORCE ROW LEVEL SECURITY"))
            count = connection.execute(text("SELECT count(*) FROM iot_wheel_review_decision")).scalar_one()
            connection.rollback()
            return version, int(count)
    finally:
        engine.dispose()


def test_downgrade_refuses_to_destroy_reassignments_outside_test_environments(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    world = _observation(client, api)
    workshop = api.user(world.tenant, "WORKSHOP_CHIEF", "SITE", "S1")
    hse = api.user(world.tenant, "HSE", "SITE", "S1")
    local = world.local.headers
    assert _post(client, local, world.measurement_id, "QUALIFIED", "Pression basse").status_code == 200
    assigned = _post(client, local, world.measurement_id, "ASSIGNED", "Atelier", workshop.user_id)
    moved = _post(
        client,
        local,
        world.measurement_id,
        "REASSIGNED",
        "Relève",
        hse.user_id,
        assignment_decision_id=assigned.json()["decision_id"],
    )
    assert moved.status_code == 200, moved.text
    # Se placer sur 0106 : les révisions suivantes ont leur propre garde.
    command.downgrade(_alembic_config(), "0106")
    try:
        before = _state()
        with monkeypatch.context() as production:
            production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
            with pytest.raises(RuntimeError, match="downgrade 0106 refusé"):
                command.downgrade(_alembic_config(), "0105")
        assert _state() == before == ("0106", before[1])
    finally:
        command.upgrade(_alembic_config(), "head")
