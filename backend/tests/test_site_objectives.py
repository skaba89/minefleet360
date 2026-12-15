"""Objectifs par site et par indicateur (FINAL99 P7, lot 17).

Aucun objectif par défaut, versions en ajout seul et jamais rétroactives, unité de la définition de
l'indicateur, course PostgreSQL entre deux saisies, objectif modifié en cours de période, lecture réservée
aux lecteurs de l'indicateur, isolation société et site (404 identiques), audit des écritures, aller-retour
de migration.
"""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from alembic import command
from app.core.config import Settings, get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.site_objectives import service
from app.site_objectives.service import Entry, effective, status_over
from tests.conftest import API, Api, TenantFixture
from tests.test_iot_review_decision_migration_0106 import _alembic_config

ALL = [i.code for i in service.INDICATORS]
RELIABILITY = ["TECHNICAL_AVAILABILITY", "MTBF", "MTTR", "UTILIZATION"]
AVAILABILITY = {"indicator": "TECHNICAL_AVAILABILITY", "unit": "%", "direction": "INCREASE"}


def _url(t: TenantFixture, site: str = "S1") -> str:
    return f"{API}/sites/{t.sites[site]}/objectives"


def _post(client: TestClient, headers: dict[str, str], url: str, **body: Any) -> Any:
    body.setdefault("reason", "Objectif fictif de test")
    body.setdefault("expected_version", 0)
    return client.post(url, headers=headers, json=body)


def _define(client: TestClient, headers: dict[str, str], url: str, **body: Any) -> dict[str, Any]:
    resp = _post(client, headers, url, **{**AVAILABILITY, "target_value": "92.5", **body})
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _read(client: TestClient, headers: dict[str, str], url: str) -> dict[str, dict[str, Any]]:
    resp = client.get(url, headers=headers)
    assert resp.status_code == 200, resp.text
    return {i["indicator"]: i for i in resp.json()["indicators"]}


def _evaluate(client: TestClient, headers: dict[str, str], url: str, start: datetime, end: datetime) -> Any:
    resp = client.get(
        f"{url}/evaluation", headers=headers, params={"from": start.isoformat(), "to": end.isoformat()}
    )
    assert resp.status_code == 200, resp.text
    return {i["indicator"]: i for i in resp.json()["indicators"]}


def _audit(client: TestClient, t: TenantFixture) -> list[dict[str, Any]]:
    resp = client.get(
        f"{API}/audit-events", headers=t.admin.headers, params={"action": "site.objective.create"}
    )
    return resp.json()["items"]  # type: ignore[no-any-return]


def _strip(body: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in body.items() if k != "request_id"}


@pytest.fixture
def world(api: Api) -> tuple[TenantFixture, dict[str, str]]:
    t = api.tenant()
    return t, api.user(t, "OPS_MANAGER").headers


# --- Absence d'objectif ------------------------------------------------------------------------------


def test_no_objective_is_ever_invented(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    indicators = _read(client, ops, _url(t))
    assert list(indicators) == ALL
    for item in indicators.values():
        assert (item["current"], item["history"], item["latest_version"]) == (None, [], 0)
        assert item["can_manage"] is True
    assert indicators["OPERATING_COST"]["unit"] is None and indicators["FUEL_DISTRIBUTED"]["period_bound"]
    now = datetime.now(UTC)
    evaluated = _evaluate(client, ops, _url(t), now - timedelta(days=30), now)
    assert {(i["status"], i["objective"], i["in_force_at_end"]) for i in evaluated.values()} == {
        ("NOT_DEFINED", None, None)
    }
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        assert db.execute(text("SELECT count(*) FROM site_objective")).scalar_one() == 0


# --- Saisie, historique, audit -----------------------------------------------------------------------


def test_versions_are_appended_traced_and_never_rewritten(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    first = _define(client, ops, _url(t), reason="Cible fictive initiale")
    assert (first["version"], first["action"], first["target_value"], first["unit"]) == (
        1,
        "DEFINE",
        "92.500",
        "%",
    )
    assert first["direction"] == "INCREASE" and first["created_by_name"] == "Nom-Test OPS_MANAGER"
    second = _define(
        client, ops, _url(t), target_value="95", expected_version=1, reason="Cible fictive relevée"
    )
    item = _read(client, ops, _url(t))["TECHNICAL_AVAILABILITY"]
    assert item["current"]["site_objective_id"] == second["site_objective_id"]
    assert [v["version"] for v in item["history"]] == [2, 1] and item["latest_version"] == 2
    assert item["history"][1] == first
    events = _audit(client, t)
    assert sorted(e["entity_id"] for e in events) == sorted(
        [first["site_objective_id"], second["site_objective_id"]]
    )
    assert {e["site_id"] for e in events} == {str(t.sites["S1"])}
    # Ajout seul : ni modification ni suppression, même directement en base.
    for statement in ("UPDATE site_objective SET target_value = 1", "DELETE FROM site_objective"):
        with new_session() as db:
            set_tenant_context(db, t.tenant_id)
            with pytest.raises(DBAPIError):
                db.execute(text(statement))
            db.rollback()
    # Retrait : une nouvelle version, l'historique reste entier.
    withdrawn = _post(
        client, ops, _url(t), indicator="TECHNICAL_AVAILABILITY", action="WITHDRAW", expected_version=2
    )
    assert withdrawn.status_code == 201, withdrawn.text
    item = _read(client, ops, _url(t))["TECHNICAL_AVAILABILITY"]
    assert item["current"] is None and [v["action"] for v in item["history"]] == [
        "WITHDRAW",
        "DEFINE",
        "DEFINE",
    ]


def test_withdraw_needs_a_previous_version_and_no_value(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    nothing = _post(client, ops, _url(t), indicator="MTTR", action="WITHDRAW")
    assert (nothing.status_code, nothing.json()["code"]) == (409, "STATE_TRANSITION_INVALID")
    _define(client, ops, _url(t), indicator="MTTR", unit="h", direction="DECREASE", target_value="12")
    valued = _post(
        client, ops, _url(t), indicator="MTTR", action="WITHDRAW", expected_version=1, target_value="3"
    )
    assert (valued.status_code, valued.json()["details"][0]["field"]) == (422, "target_value")
    assert _audit(client, t).__len__() == 1


def test_body_cannot_carry_tenant_or_unknown_fields(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    resp = _post(client, ops, _url(t), **AVAILABILITY, target_value="90", tenant_id=str(t.tenant_id))
    assert (resp.status_code, resp.json()["code"]) == (422, "VALIDATION_ERROR")


# --- Unités ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({**AVAILABILITY, "unit": "h", "target_value": "90"}, "OBJECTIVE_UNIT_INVALID"),
        ({**AVAILABILITY, "target_value": "100.5"}, "VALIDATION_ERROR"),
        (
            {"indicator": "MTBF", "unit": "min", "direction": "INCREASE", "target_value": "300"},
            "OBJECTIVE_UNIT_INVALID",
        ),
        (
            {"indicator": "PRODUCTIVITY", "unit": "t", "direction": "INCREASE", "target_value": "30"},
            "OBJECTIVE_UNIT_INVALID",
        ),
        (
            {"indicator": "CYCLE_TIME", "unit": "s", "direction": "DECREASE", "target_value": "30"},
            "OBJECTIVE_UNIT_INVALID",
        ),
        (
            {
                "indicator": "OPERATING_COST",
                "unit": "gnf",
                "direction": "DECREASE",
                "target_value": "9",
                "period_days": 30,
            },
            "OBJECTIVE_UNIT_INVALID",
        ),
        (
            {"indicator": "OPERATING_COST", "unit": "GNF", "direction": "DECREASE", "target_value": "9"},
            "VALIDATION_ERROR",
        ),
        (
            {
                "indicator": "FUEL_DISTRIBUTED",
                "unit": "L",
                "direction": "DECREASE",
                "target_value": "9",
                "period_days": 14,
            },
            "VALIDATION_ERROR",
        ),
        (
            {
                "indicator": "MTTR",
                "unit": "h",
                "direction": "DECREASE",
                "target_value": "9",
                "period_days": 30,
            },
            "VALIDATION_ERROR",
        ),
        ({"indicator": "MTTR", "unit": "h", "target_value": "9"}, "VALIDATION_ERROR"),
        (
            {"indicator": "MTTR", "unit": "h", "direction": "DECREASE", "target_value": "-1"},
            "VALIDATION_ERROR",
        ),
        ({"indicator": "MTTR", "direction": "DECREASE", "target_value": "9"}, "VALIDATION_ERROR"),
    ],
)
def test_unit_and_reference_period_follow_the_indicator_definition(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]], body: dict[str, Any], code: str
) -> None:
    t, ops = world
    resp = _post(client, ops, _url(t), **body)
    assert (resp.status_code, resp.json()["code"]) == (422, code), resp.text
    assert _audit(client, t) == []


def test_accepted_units_and_database_backstop(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    cost = _define(
        client,
        ops,
        _url(t),
        indicator="OPERATING_COST",
        unit="USD",
        direction="DECREASE",
        target_value="1500",
        period_days=30,
    )
    fuel = _define(
        client,
        ops,
        _url(t),
        indicator="FUEL_DISTRIBUTED",
        unit="L",
        direction="DECREASE",
        target_value="20000",
        period_days=7,
    )
    assert (cost["unit"], cost["period_days"], fuel["period_days"]) == ("USD", 30, 7)
    # Une écriture qui contournerait l'API bute sur les contraintes de la base.
    with new_session() as db:
        set_tenant_context(db, t.tenant_id)
        with pytest.raises(IntegrityError, match="ck_site_objective_unit"):
            db.execute(
                text(
                    "INSERT INTO site_objective (tenant_id, site_id, indicator, version, action, "
                    "target_value, unit, direction, valid_from, reason, created_by) VALUES (:t, :s, 'MTBF', "
                    "1, 'DEFINE', 5, '%', 'INCREASE', now(), 'contournement', :u)"
                ),
                {"t": t.tenant_id, "s": t.sites["S1"], "u": t.admin.user_id},
            )
        db.rollback()


# --- Validité temporelle -----------------------------------------------------------------------------


def test_effective_dates_never_rewrite_the_past(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    past = datetime.now(UTC) - timedelta(hours=1)
    resp = _post(client, ops, _url(t), **AVAILABILITY, target_value="90", valid_from=past.isoformat())
    assert (resp.status_code, resp.json()["code"]) == (422, "OBJECTIVE_RETROACTIVE")
    soon = datetime.now(UTC) + timedelta(days=1)
    reversed_ = _post(
        client,
        ops,
        _url(t),
        **AVAILABILITY,
        target_value="90",
        valid_from=soon.isoformat(),
        valid_until=soon.isoformat(),
    )
    assert (reversed_.status_code, reversed_.json()["details"][0]["field"]) == (422, "valid_until")
    naive = _post(client, ops, _url(t), **AVAILABILITY, target_value="90", valid_from="2030-01-01T00:00:00")
    assert naive.status_code == 422


def test_objective_changing_during_the_period_gives_no_single_target(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    url = _url(t)
    first = _define(client, ops, url, target_value="90")
    now = datetime.now(UTC)
    later = now + timedelta(days=2)
    second = _define(client, ops, url, target_value="94", expected_version=1, valid_from=later.isoformat())
    _post(
        client,
        ops,
        url,
        indicator="TECHNICAL_AVAILABILITY",
        action="WITHDRAW",
        expected_version=2,
        valid_from=(now + timedelta(days=5)).isoformat(),
    )
    _define(
        client,
        ops,
        url,
        indicator="MTTR",
        unit="h",
        direction="DECREASE",
        target_value="10",
        valid_until=(now + timedelta(days=1)).isoformat(),
    )

    def at(start: timedelta, end: timedelta) -> dict[str, Any]:
        return _evaluate(client, ops, url, now + start, now + end)

    # Avant la première saisie : rien, sans valeur inventée.
    assert at(-timedelta(days=30), -timedelta(days=1))["TECHNICAL_AVAILABILITY"]["status"] == "NOT_DEFINED"
    # Période qui commence avant la saisie : l'objectif n'a pas couvert toute la période.
    assert (
        at(-timedelta(days=30), timedelta(hours=1))["TECHNICAL_AVAILABILITY"]["status"]
        == "CHANGED_DURING_PERIOD"
    )
    window = at(timedelta(hours=1), timedelta(days=1))
    assert window["TECHNICAL_AVAILABILITY"]["status"] == "DEFINED"
    assert window["TECHNICAL_AVAILABILITY"]["objective"]["site_objective_id"] == first["site_objective_id"]
    assert window["MTTR"]["status"] == "DEFINED"
    spanning = at(timedelta(days=1), timedelta(days=3))
    assert (
        spanning["TECHNICAL_AVAILABILITY"]["status"],
        spanning["TECHNICAL_AVAILABILITY"]["objective"],
    ) == (
        "CHANGED_DURING_PERIOD",
        None,
    )
    # Pour information seulement : l'objectif en vigueur à la fin de la période (aucun écart n'en est tiré).
    at_end = spanning["TECHNICAL_AVAILABILITY"]["in_force_at_end"]
    assert at_end["site_objective_id"] == second["site_objective_id"]
    assert (
        window["TECHNICAL_AVAILABILITY"]["in_force_at_end"]["site_objective_id"] == first["site_objective_id"]
    )
    # Expiration (valid_until) : l'objectif cesse de lui-même.
    assert spanning["MTTR"]["status"] == "NOT_DEFINED"
    assert at(timedelta(hours=12), timedelta(days=2))["MTTR"]["status"] == "CHANGED_DURING_PERIOD"
    assert at(timedelta(days=2), timedelta(days=3))["MTTR"]["status"] == "NOT_DEFINED"
    replaced = at(timedelta(days=3), timedelta(days=4))["TECHNICAL_AVAILABILITY"]
    assert (replaced["status"], replaced["objective"]["site_objective_id"]) == (
        "DEFINED",
        second["site_objective_id"],
    )
    assert at(timedelta(days=6), timedelta(days=7))["TECHNICAL_AVAILABILITY"]["status"] == "NOT_DEFINED"
    # Maintenant : la première version reste en vigueur, la suivante est annoncée dans l'historique.
    assert _read(client, ops, url)["TECHNICAL_AVAILABILITY"]["current"]["version"] == 1
    bad = client.get(
        f"{url}/evaluation", headers=ops, params={"from": now.isoformat(), "to": now.isoformat()}
    )
    assert bad.status_code == 422
    too_long = client.get(
        f"{url}/evaluation",
        headers=ops,
        params={"from": (now - timedelta(days=400)).isoformat(), "to": now.isoformat()},
    )
    assert too_long.status_code == 422
    naive = client.get(
        f"{url}/evaluation", headers=ops, params={"from": "2026-12-01T00:00:00", "to": "2026-12-02T00:00:00"}
    )
    assert naive.status_code == 422


def _e(version: int, start: datetime, action: str = "DEFINE", until: datetime | None = None) -> Entry:
    return Entry(uuid.uuid4(), version, action, start, until)


def test_timeline_latest_version_wins_from_its_own_date() -> None:
    t0 = datetime(2027, 1, 1, tzinfo=UTC)
    day = timedelta(days=1)
    v1 = _e(1, t0 + 10 * day)
    v2 = _e(2, t0 + 5 * day)  # saisie plus tard, effet plus tôt : elle remplace la première dès son effet
    entries = [v1, v2]
    assert effective(entries, t0) is None
    assert effective(entries, t0 + 6 * day) == v2
    assert effective(entries, t0 + 12 * day) == v2
    assert status_over(entries, t0 + 6 * day, t0 + 20 * day) == ("DEFINED", v2)
    assert status_over(entries, t0, t0 + 6 * day) == ("CHANGED_DURING_PERIOD", None)
    assert status_over([], t0, t0 + day) == ("NOT_DEFINED", None)
    expiring = [_e(1, t0, until=t0 + day)]
    assert status_over(expiring, t0, t0 + day) == ("DEFINED", expiring[0])
    assert status_over(expiring, t0, t0 + 2 * day) == ("CHANGED_DURING_PERIOD", None)


# --- Concurrence -------------------------------------------------------------------------------------


def test_two_simultaneous_saves_keep_exactly_one(
    client: TestClient, world: tuple[TenantFixture, dict[str, str]]
) -> None:
    t, ops = world
    barrier = Barrier(2)

    def save(value: str) -> int:
        barrier.wait()
        return _post(client, ops, _url(t), **AVAILABILITY, target_value=value).status_code  # type: ignore[no-any-return]

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(pool.map(save, ["91", "93"]))
    assert statuses == [201, 409]
    item = _read(client, ops, _url(t))["TECHNICAL_AVAILABILITY"]
    assert item["latest_version"] == 1 and len(item["history"]) == 1 and len(_audit(client, t)) == 1
    # Version périmée : refus explicite, la dernière version connue est renvoyée.
    stale = _post(client, ops, _url(t), **AVAILABILITY, target_value="99")
    assert (stale.status_code, stale.json()["code"], stale.json()["details"]) == (
        409,
        "VERSION_CONFLICT",
        {"latest_version": 1},
    )


# --- Droits ------------------------------------------------------------------------------------------


def test_objectives_are_read_only_by_readers_of_the_indicator(client: TestClient, api: Api) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER").headers
    for body in (
        {**AVAILABILITY, "target_value": "90"},
        {"indicator": "PRODUCTIVITY", "unit": "t/h", "direction": "INCREASE", "target_value": "35"},
        {"indicator": "CYCLE_TIME", "unit": "min", "direction": "DECREASE", "target_value": "25"},
        {
            "indicator": "FUEL_DISTRIBUTED",
            "unit": "L",
            "direction": "DECREASE",
            "target_value": "9000",
            "period_days": 7,
        },
    ):
        _define(client, ops, _url(t), **body)
    expected = {
        ("WORKSHOP_CHIEF", "TENANT", None): [*RELIABILITY, "OPERATING_COST"],
        ("HSE", "TENANT", None): ["CYCLE_TIME"],
        ("DISPATCHER", "SITE", "S1"): ["CYCLE_TIME"],
        ("FUEL_MANAGER", "SITE", "S1"): ["FUEL_DISTRIBUTED"],
        ("TENANT_ADMIN", "TENANT", None): ["FUEL_DISTRIBUTED"],
        ("FINANCE", "TENANT", None): ALL,
        ("AUDITOR", "TENANT", None): ALL,
        ("DIRECTION", "TENANT", None): ALL,
    }
    for (role, scope, site), codes in expected.items():
        headers = t.admin.headers if role == "TENANT_ADMIN" else api.user(t, role, scope, site).headers
        seen = _read(client, headers, _url(t))
        assert list(seen) == codes, role
        assert all(i["can_manage"] is (role == "TENANT_ADMIN") for i in seen.values()), role
        now = datetime.now(UTC)
        assert list(_evaluate(client, headers, _url(t), now, now + timedelta(hours=1))) == codes, role
    # Le tonnage exige dispatch.indicators.read : l'atelier ne voit pas l'objectif de productivité.
    chief = api.user(t, "WORKSHOP_CHIEF").headers
    body = client.get(_url(t), headers=chief).text
    assert '"35.000"' not in body and "PRODUCTIVITY" not in body
    for role in ("DRIVER", "HR", "MECHANIC", "STOREKEEPER"):
        denied = client.get(
            _url(t),
            headers=api.user(
                t, role, "SITE" if role == "DRIVER" else "TENANT", "S1" if role == "DRIVER" else None
            ).headers,
        )
        assert (denied.status_code, denied.json()["code"]) == (403, "PERMISSION_DENIED"), role


def test_writers_and_their_limits(client: TestClient, api: Api) -> None:
    t = api.tenant()
    # TENANT_ADMIN ne fixe que ce qu'il lit (carburant) ; ailleurs, refus sans écriture.
    refused = _post(client, t.admin.headers, _url(t), **AVAILABILITY, target_value="90")
    assert (refused.status_code, refused.json()["code"]) == (403, "PERMISSION_DENIED")
    fuel = _define(
        client,
        t.admin.headers,
        _url(t),
        indicator="FUEL_DISTRIBUTED",
        unit="L",
        direction="DECREASE",
        target_value="5000",
        period_days=30,
    )
    assert fuel["created_by"] == str(t.admin.user_id)
    site_ops = api.user(t, "OPS_MANAGER", "SITE", "S1").headers
    _define(client, site_ops, _url(t))
    for role, scope, site in (
        ("WORKSHOP_CHIEF", "TENANT", None),
        ("FINANCE", "TENANT", None),
        ("DIRECTION", "TENANT", None),
    ):
        resp = _post(
            client,
            api.user(t, role, scope, site).headers,
            _url(t),
            **AVAILABILITY,
            target_value="1",
            expected_version=1,
        )
        assert (resp.status_code, resp.json()["code"]) == (403, "PERMISSION_DENIED"), role
    assert len(_audit(client, t)) == 2


def test_other_site_and_other_company_are_indistinguishable_from_missing(
    client: TestClient, api: Api
) -> None:
    a, b = api.tenant(), api.tenant()
    a_ops = api.user(a, "OPS_MANAGER").headers
    _define(client, a_ops, _url(a))
    s2_ops = api.user(a, "OPS_MANAGER", "SITE", "S2").headers
    b_ops = api.user(b, "OPS_MANAGER").headers
    missing_url = f"{API}/sites/{uuid.uuid4()}/objectives"
    now = datetime.now(UTC)
    window = {"from": (now - timedelta(days=1)).isoformat(), "to": now.isoformat()}
    for headers in (s2_ops, b_ops, b.admin.headers):
        for suffix, params in (("", None), ("/evaluation", window)):
            foreign = client.get(_url(a) + suffix, headers=headers, params=params)
            missing = client.get(missing_url + suffix, headers=headers, params=params)
            assert foreign.status_code == missing.status_code == 404
            assert _strip(foreign.json()) == _strip(missing.json())
        written = _post(client, headers, _url(a), **AVAILABILITY, target_value="1", expected_version=1)
        absent = _post(client, headers, missing_url, **AVAILABILITY, target_value="1", expected_version=1)
        assert written.status_code == absent.status_code == 404
        assert _strip(written.json()) == _strip(absent.json())
    assert _read(client, s2_ops, _url(a, "S2"))["TECHNICAL_AVAILABILITY"]["current"] is None
    assert _read(client, a_ops, _url(a))["TECHNICAL_AVAILABILITY"]["latest_version"] == 1
    assert len(_audit(client, a)) == 1 and _audit(client, b) == []
    # RLS : la société B ne voit aucune ligne de A, même par une requête directe.
    with new_session() as db:
        set_tenant_context(db, b.tenant_id)
        assert db.execute(text("SELECT count(*) FROM site_objective")).scalar_one() == 0


# --- Migration ---------------------------------------------------------------------------------------

_FINGERPRINT = (
    "SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {table} t WHERE tenant_id = :t"
)
_TABLES = ("vehicle", "site", "user_account", "audit_event", "data_quality_run")


def _fingerprints(tenant_id: uuid.UUID) -> dict[str, str]:
    engine = create_engine(get_settings().database_url(owner=True), hide_parameters=True)
    try:
        with engine.connect() as conn:
            prints = {}
            for table in _TABLES:
                conn.execute(text(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY"))
                prints[table] = conn.execute(
                    text(_FINGERPRINT.format(table=table)), {"t": tenant_id}
                ).scalar_one()
            conn.rollback()
            return prints
    finally:
        engine.dispose()


def test_migration_round_trip_preserves_other_data(
    client: TestClient, api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER").headers
    run = client.post(
        f"{API}/data-quality/runs", headers={**t.admin.headers, "Idempotency-Key": uuid.uuid4().hex}, json={}
    )
    assert run.status_code == 201, run.text
    _define(client, ops, _url(t))
    before = _fingerprints(t.tenant_id)
    with monkeypatch.context() as production:
        production.setattr(Settings, "destructive_migrations_allowed", property(lambda _self: False))
        with pytest.raises(RuntimeError, match="downgrade refusé"):
            command.downgrade(_alembic_config(), "0111")
    assert _read(client, ops, _url(t))["TECHNICAL_AVAILABILITY"]["latest_version"] == 1
    command.downgrade(_alembic_config(), "0111")
    command.upgrade(_alembic_config(), "head")
    assert _fingerprints(t.tenant_id) == before
    # Les objectifs, détruits par le retour arrière autorisé en test, repartent vides et la saisie fonctionne.
    assert _read(client, ops, _url(t))["TECHNICAL_AVAILABILITY"]["latest_version"] == 0
    assert _define(client, ops, _url(t))["version"] == 1
