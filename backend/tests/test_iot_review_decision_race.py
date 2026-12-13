"""P01-C : courses PostgreSQL réelles sur une même décision d'anomalie de roue."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import Api
from tests.test_iot_review_decision import _observation, _post


def _race(client: TestClient, headers: dict[str, str], measurement_id, notes: tuple[str, str]):
    barrier = Barrier(2)

    def submit(note: str):
        barrier.wait(timeout=10)
        return _post(client, headers, measurement_id, "QUALIFIED", note)

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(submit, notes))


def _count(tenant_id) -> int:
    with new_session() as db:
        set_tenant_context(db, tenant_id)
        return int(
            db.scalar(
                text("SELECT count(*) FROM iot_wheel_review_decision WHERE tenant_id = :tenant"),
                {"tenant": tenant_id},
            )
        )


def test_concurrent_conflicting_qualifications_keep_a_single_decision(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    results = _race(client, world.local.headers, world.measurement_id, ("Motif A", "Motif B"))
    assert sorted(result.status_code for result in results) == [200, 409]
    assert _count(world.tenant.tenant_id) == 1


def test_concurrent_identical_qualifications_are_idempotent(client: TestClient, api: Api) -> None:
    world = _observation(client, api)
    results = _race(client, world.local.headers, world.measurement_id, ("Même motif", "Même motif"))
    assert [result.status_code for result in results] == [200, 200], [r.text for r in results]
    assert results[0].json()["decision_id"] == results[1].json()["decision_id"]
    assert _count(world.tenant.tenant_id) == 1
