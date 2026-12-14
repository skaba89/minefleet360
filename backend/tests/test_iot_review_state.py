"""P01-C : l'état courant d'une observation n'est jamais masqué par la limite des listes de décisions."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.iot.models import IoTWheelMeasurement
from app.iot.review_storage import persist_review_events
from app.iot.wheel_review_rules import ReviewLimits
from tests.conftest import API, Account, Api, TenantFixture
from tests.test_iot_review_decision import _post
from tests.test_iot_review_decision_workflow import Assigned, _assigned, _reassign

PERIOD = {"start": "2026-12-09T00:00:00Z", "end": "2026-12-09T00:00:01Z"}


def _long_chain(ctx: Assigned, length: int) -> UUID:
    """`length` réaffectations alternées HSE / atelier, insérées telles que l'API les aurait écrites."""
    tenant = ctx.world.tenant
    previous = UUID(ctx.assignment_id)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        started: datetime = db.execute(
            text("SELECT max(recorded_at) FROM iot_wheel_review_decision WHERE tenant_id = :tenant"),
            {"tenant": tenant.tenant_id},
        ).scalar_one()
        rows = []
        for index in range(length):
            decision_id = uuid4()
            rows.append(
                {
                    "id": decision_id,
                    "tenant": tenant.tenant_id,
                    "site": tenant.sites["S1"],
                    "measurement": ctx.world.measurement_id,
                    "assignee": (ctx.hse if index % 2 == 0 else ctx.workshop).user_id,
                    "assignment": previous,
                    "note": f"Relève {index + 1}",
                    "actor": ctx.world.local.user_id,
                    "at": started + timedelta(microseconds=index + 1),
                }
            )
            previous = decision_id
        db.execute(
            text(
                "INSERT INTO iot_wheel_review_decision (decision_id, tenant_id, site_id, measurement_id, "
                "review_code, action, assignee_user_id, assignment_decision_id, note, actor_user_id, "
                "recorded_at) VALUES (:id, :tenant, :site, :measurement, 'LOW_PRESSURE', 'REASSIGNED', "
                ":assignee, :assignment, :note, :actor, :at)"
            ),
            rows,
        )
        db.commit()
    return previous


def test_decision_list_keeps_the_latest_decision_beyond_its_limit(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    last = _long_chain(ctx, 510)
    url = f"{API}/iot/sensors/{ctx.world.sensor_id}/review-decisions"
    for limit in (100, 500):
        listed = client.get(url, headers=ctx.world.local.headers, params={**PERIOD, "limit": limit})
        assert listed.status_code == 200, listed.text
        assert len(listed.json()) == limit
        assert listed.json()[-1]["decision_id"] == str(last)
        assert listed.headers["X-Result-Truncated"] == "true"


def test_decision_history_is_fully_reachable_page_by_page(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    _long_chain(ctx, 8)  # 10 décisions au total avec QUALIFIED et ASSIGNED
    url = f"{API}/iot/sensors/{ctx.world.sensor_id}/review-decisions"
    headers = ctx.world.local.headers
    complete = client.get(url, headers=headers, params=PERIOD)
    assert complete.headers["X-Result-Truncated"] == "false"
    pages, flags = [], []
    for offset in (0, 4, 8):
        page = client.get(url, headers=headers, params={**PERIOD, "limit": 4, "offset": offset})
        assert page.status_code == 200, page.text
        pages.insert(0, page.json())
        flags.append(page.headers["X-Result-Truncated"])
    assert [row for page in pages for row in page] == complete.json()
    assert len(complete.json()) == 10
    assert flags == ["true", "true", "false"]
    assert client.get(url, headers=headers, params={**PERIOD, "offset": -1}).status_code == 422


def _states(client: TestClient, ctx: Assigned, account: Account | None = None, **params: int) -> dict:
    response = client.get(
        f"{API}/iot/sensors/{ctx.world.sensor_id}/review-states",
        headers=(account or ctx.world.local).headers,
        params={**PERIOD, **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _state(client: TestClient, ctx: Assigned, account: Account | None = None) -> dict:
    (state,) = _states(client, ctx, account)["items"]
    return state


def _second_observation(ctx: Assigned) -> UUID:
    """Seconde anomalie du même capteur, plus récente, dans la même période."""
    tenant = ctx.world.tenant
    measured = datetime(2026, 12, 9, tzinfo=UTC) + timedelta(milliseconds=100)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        measurement = IoTWheelMeasurement(
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            sensor_id=ctx.world.sensor_id,
            source_kind="PHYSICAL",
            sensor_kind="TPMS",
            external_event_id="review-state-second",
            digest="d" * 64,
            measured_at=measured,
            received_at=measured,
            pressure_kpa=500,
        )
        db.add(measurement)
        db.flush()
        assert persist_review_events(
            db,
            tenant_id=tenant.tenant_id,
            site_id=tenant.sites["S1"],
            measurement_id=measurement.measurement_id,
            limits=ReviewLimits(600, 1000, 100),
            evaluated_at=measured,
            maximum_age=timedelta(minutes=5),
            future_tolerance=timedelta(seconds=5),
        ) == ("LOW_PRESSURE",)
        measurement_id: UUID = measurement.measurement_id
        db.commit()
    return measurement_id


def test_state_is_computed_on_the_whole_history(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    last = _long_chain(ctx, 510)
    measurement_id = ctx.world.measurement_id
    state = _state(client, ctx)
    assert state["status"] == "REASSIGNED"
    assert state["version"] == 512
    assert state["assignment_decision_id"] == str(last)
    assert state["assignee_user_id"] == str(ctx.workshop.user_id)
    assert state["acknowledged"] is False
    # L'état renvoyé suffit à agir : prise en compte puis clôture au-delà de 500 décisions.
    assert _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200
    assert _state(client, ctx)["status"] == "ACKNOWLEDGED"
    closed = _post(
        client,
        ctx.world.local.headers,
        measurement_id,
        "RESOLVED",
        "Pneu remplacé",
        resolution_code="TYRE_REPLACED",
    )
    assert closed.status_code == 200, closed.text
    state = _state(client, ctx)
    assert (state["status"], state["resolution_code"], state["version"]) == ("RESOLVED", "TYRE_REPLACED", 514)


def test_busy_observation_does_not_hide_the_state_of_another(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    second = _second_observation(ctx)
    local = ctx.world.local.headers
    assert _post(client, local, second, "QUALIFIED", "Seconde anomalie").status_code == 200
    _long_chain(ctx, 120)
    body = _states(client, ctx, limit=2)
    assert body["truncated"] is False
    by_measurement = {item["measurement_id"]: item for item in body["items"]}
    assert by_measurement[str(second)]["status"] == "QUALIFIED"
    assert by_measurement[str(ctx.world.measurement_id)]["status"] == "REASSIGNED"
    # La limite ne porte que sur les observations, et elle est annoncée : la plus récente d'abord.
    shortened = _states(client, ctx, limit=1)
    assert shortened["truncated"] is True
    assert [item["measurement_id"] for item in shortened["items"]] == [str(second)]


def test_state_follows_every_step_of_the_workflow(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    local = ctx.world.local.headers
    second = _second_observation(ctx)

    def state_of(measurement_id: UUID) -> dict:
        items = _states(client, ctx)["items"]
        return next(item for item in items if item["measurement_id"] == str(measurement_id))

    pending = state_of(second)
    assert pending["status"] is None and pending["version"] == 0 and pending["last_decision_at"] is None
    assert pending["assignment_decision_id"] is None and pending["assignee_eligible"] is None
    assert _post(client, local, second, "QUALIFIED", "Pression basse").status_code == 200
    assert state_of(second)["status"] == "QUALIFIED"
    measurement_id = ctx.world.measurement_id
    assigned = state_of(measurement_id)
    assert (assigned["status"], assigned["version"]) == ("ASSIGNED", 2)
    assert assigned["assignment_decision_id"] == ctx.assignment_id
    assert assigned["assignee_display_name"] == "Nom-Test WORKSHOP_CHIEF"
    assert assigned["assignee_eligible"] is True
    assert _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200
    assert state_of(measurement_id)["status"] == "ACKNOWLEDGED"
    moved = _reassign(client, local, ctx, ctx.hse.user_id, ctx.assignment_id, "Relève")
    assert moved.status_code == 200, moved.text
    reassigned = state_of(measurement_id)
    # La prise en compte du précédent affectataire ne vaut pas pour le nouveau.
    assert (reassigned["status"], reassigned["acknowledged"]) == ("REASSIGNED", False)
    assert reassigned["assignment_decision_id"] == moved.json()["decision_id"]


def test_legacy_acknowledgement_without_link_counts_for_the_initial_assignment(
    client: TestClient, api: Api
) -> None:
    ctx = _assigned(client, api)
    tenant = ctx.world.tenant
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        db.execute(
            text(
                "INSERT INTO iot_wheel_review_decision (decision_id, tenant_id, site_id, measurement_id, "
                "review_code, action, note, actor_user_id, recorded_at) VALUES "
                "(:id, :tenant, :site, :measurement, 'LOW_PRESSURE', 'ACKNOWLEDGED', 'avant 0106', "
                ":actor, now())"
            ),
            {
                "id": uuid4(),
                "tenant": tenant.tenant_id,
                "site": tenant.sites["S1"],
                "measurement": ctx.world.measurement_id,
                "actor": ctx.workshop.user_id,
            },
        )
        db.commit()
    assert _state(client, ctx)["status"] == "ACKNOWLEDGED"
    local = ctx.world.local.headers
    assert _reassign(client, local, ctx, ctx.hse.user_id, ctx.assignment_id, "Relève").status_code == 200
    assert _state(client, ctx)["status"] == "REASSIGNED"


def test_state_access_is_scoped_and_hides_rights_from_plain_readers(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    url = f"{API}/iot/sensors/{world.sensor_id}/review-states"
    assert client.get(url, params=PERIOD).status_code == 401
    assert client.get(url, headers=world.driver.headers, params=PERIOD).status_code == 403
    for outsider in (world.remote, world.other.admin):
        assert client.get(url, headers=outsider.headers, params=PERIOD).status_code == 404
    local = world.local.headers
    unknown = f"{API}/iot/sensors/{uuid4()}/review-states"
    assert client.get(unknown, headers=local, params=PERIOD).status_code == 404
    for invalid in ({"limit": 501}, {"limit": 0}, {"end": PERIOD["start"]}, {"end": "2027-03-01T00:00:00Z"}):
        assert client.get(url, headers=local, params={**PERIOD, **invalid}).status_code == 422
    reader = _state(client, ctx, world.mechanic)
    assert reader["status"] == "ASSIGNED" and reader["assignee_user_id"] == str(ctx.workshop.user_id)
    assert reader["assignee_display_name"] is None and reader["assignee_eligible"] is None


def revoke_roles(client: TestClient, tenant: TenantFixture, user_id: UUID) -> None:
    listed = client.get(
        f"{API}/role-assignments", headers=tenant.admin.headers, params={"user_id": str(user_id)}
    )
    assert listed.status_code == 200 and listed.json()["items"], listed.text
    for item in listed.json()["items"]:
        revoked = client.post(
            f"{API}/role-assignments/{item['user_role_assignment_id']}/revoke",
            headers={**tenant.admin.headers, "If-Match": f'"{item["row_version"]}"'},
        )
        assert revoked.status_code == 200, revoked.text


def deactivate(client: TestClient, tenant: TenantFixture, user_id: UUID) -> None:
    url = f"{API}/users/{user_id}"
    etag = client.get(url, headers=tenant.admin.headers).headers["ETag"]
    done = client.post(f"{url}/deactivate", headers={**tenant.admin.headers, "If-Match": etag})
    assert done.status_code == 200, done.text


@pytest.mark.parametrize("withdraw", [revoke_roles, deactivate])
def test_assignee_losing_rights_is_flagged_and_can_be_replaced(
    client: TestClient, api: Api, withdraw
) -> None:
    ctx = _assigned(client, api)
    tenant, local = ctx.world.tenant, ctx.world.local.headers
    url = f"{API}/iot/sensors/{ctx.world.sensor_id}/review-decisions"
    before = client.get(url, headers=local, params=PERIOD).json()
    assert _state(client, ctx)["assignee_eligible"] is True
    withdraw(client, tenant, ctx.workshop.user_id)
    flagged = _state(client, ctx)
    assert flagged["status"] == "ASSIGNED" and flagged["assignee_eligible"] is False
    assert flagged["assignee_user_id"] == str(ctx.workshop.user_id)
    assert flagged["assignee_display_name"] == "Nom-Test WORKSHOP_CHIEF"
    assert client.get(url, headers=local, params=PERIOD).json() == before
    refused = _post(client, ctx.workshop.headers, ctx.world.measurement_id, "ACKNOWLEDGED", "Trop tard")
    assert refused.status_code in (401, 403)
    moved = _reassign(
        client, local, ctx, ctx.hse.user_id, flagged["assignment_decision_id"], "Affectataire indisponible"
    )
    assert moved.status_code == 200, moved.text
    repaired = _state(client, ctx)
    assert repaired["assignee_user_id"] == str(ctx.hse.user_id) and repaired["assignee_eligible"] is True
    assert client.get(url, headers=local, params=PERIOD).json()[:-1] == before


def _directory(client: TestClient, ctx: Assigned, account: Account, **params: int):
    return client.get(
        f"{API}/iot/sensors/{ctx.world.sensor_id}/review-assignees", headers=account.headers, params=params
    )


def test_assignee_directory_lists_exactly_the_accounts_accepted_by_assignment(
    client: TestClient, api: Api
) -> None:
    ctx = _assigned(client, api)
    world, tenant = ctx.world, ctx.world.tenant
    tenant_wide = api.user(tenant, "HSE")
    invited = api.user(tenant, "HSE", "SITE", "S1", activate=False)
    disabled = api.user(tenant, "HSE", "SITE", "S1")
    revoked = api.user(tenant, "OPS_MANAGER", "SITE", "S1")
    expired = api.user(tenant, "OPS_MANAGER", "SITE", "S1")
    deactivate(client, tenant, disabled.user_id)
    revoke_roles(client, tenant, revoked.user_id)
    with new_session() as db:
        set_tenant_context(db, tenant.tenant_id)
        db.execute(
            text(
                "UPDATE user_role_assignment SET valid_from = now() - interval '2 days', "
                "valid_to = now() - interval '1 day' WHERE user_account_id = :user"
            ),
            {"user": expired.user_id},
        )
        db.commit()
    response = _directory(client, ctx, world.local)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["truncated"] is False
    assert all(set(item) == {"user_account_id", "display_name"} for item in body["items"])
    listed = {UUID(item["user_account_id"]) for item in body["items"]}
    eligible = (world.admin, world.local, ctx.workshop, ctx.hse, tenant_wide)
    assert listed == {account.user_id for account in eligible}
    assert [item["display_name"] for item in body["items"]] == sorted(
        item["display_name"] for item in body["items"]
    )
    # Même règle que l'écriture : tout compte absent de l'annuaire est refusé, tout compte listé accepté.
    absent = (
        world.driver,
        world.mechanic,
        world.remote,
        world.other.admin,
        invited,
        disabled,
        revoked,
        expired,
    )
    for account in absent:
        refused = _reassign(client, world.local.headers, ctx, account.user_id, ctx.assignment_id, "Refus")
        assert refused.status_code == 404, refused.text
    current = ctx.assignment_id
    for account in (tenant_wide, world.admin, world.local, ctx.hse, ctx.workshop):
        moved = _reassign(client, world.local.headers, ctx, account.user_id, current, "Relève")
        assert moved.status_code == 200, moved.text
        current = moved.json()["decision_id"]
    bounded = _directory(client, ctx, world.local, limit=2).json()
    assert bounded["truncated"] is True and bounded["items"] == body["items"][:2]


def test_assignee_directory_access_is_scoped(client: TestClient, api: Api) -> None:
    ctx = _assigned(client, api)
    world = ctx.world
    url = f"{API}/iot/sensors/{world.sensor_id}/review-assignees"
    assert client.get(url).status_code == 401
    for forbidden in (world.driver, world.mechanic):
        assert _directory(client, ctx, forbidden).status_code == 403
    for outsider in (world.remote, world.other.admin):
        assert _directory(client, ctx, outsider).status_code == 404
    unknown = f"{API}/iot/sensors/{uuid4()}/review-assignees"
    assert client.get(unknown, headers=world.local.headers).status_code == 404
    assert _directory(client, ctx, world.local, limit=501).status_code == 422


def test_open_observation_older_than_the_period_is_announced_and_reachable(
    client: TestClient, api: Api
) -> None:
    ctx = _assigned(client, api)
    url = f"{API}/iot/sensors/{ctx.world.sensor_id}/review-states"
    later = {"start": "2026-12-10T00:00:00Z", "end": "2026-12-11T00:00:00Z"}

    def read(**extra: object) -> dict:
        response = client.get(url, headers=ctx.world.local.headers, params={**later, **extra})
        assert response.status_code == 200, response.text
        return response.json()

    hidden = read()
    assert (hidden["items"], hidden["older_unresolved"]) == ([], True)
    assert _states(client, ctx)["older_unresolved"] is False  # dans la période : déjà affichée
    second = _second_observation(ctx)
    found = read(unresolved_only=True)
    assert [item["measurement_id"] for item in found["items"]] == [str(second), str(ctx.world.measurement_id)]
    assert (found["items"][1]["status"], found["older_unresolved"]) == ("ASSIGNED", False)
    assert read(unresolved_only=True, limit=1)["truncated"] is True
    # La fin de période reste respectée.
    assert (
        client.get(
            url,
            headers=ctx.world.local.headers,
            params={"start": "2026-12-01T00:00:00Z", "end": "2026-12-02T00:00:00Z", "unresolved_only": True},
        ).json()["items"]
        == []
    )

    measurement_id = ctx.world.measurement_id
    assert _post(client, ctx.workshop.headers, measurement_id, "ACKNOWLEDGED", "Vu").status_code == 200
    closed = _post(
        client,
        ctx.world.local.headers,
        measurement_id,
        "RESOLVED",
        "Regonflé",
        resolution_code="PRESSURE_CORRECTED",
    )
    assert closed.status_code == 200, closed.text
    assert [item["measurement_id"] for item in read(unresolved_only=True)["items"]] == [str(second)]
    assert read()["older_unresolved"] is True
