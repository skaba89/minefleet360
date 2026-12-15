"""P06-A : temps de rotation par trajet, vérifiés sur des durées connues (données fictives)."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.dispatch import cycle_statistics
from tests.conftest import API, Api
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _mission, _refs

URL = f"{API}/dispatch-indicators/cycles"
DAY = datetime(2026, 12, 1, 8, tzinfo=UTC)
PERIOD = {"period_start": "2026-12-01T00:00:00Z", "period_end": "2026-12-08T00:00:00Z"}


def _route(client: TestClient, w: World, minutes: list[int], site: str = "S1") -> str:  # noqa: F811
    """Mission d'un nouveau trajet, une rotation terminée par durée : 1 min de chargement, 1 de vidage."""
    mission = _mission(client, w, _assignment(client, w, site), _refs(client, w, site)).json()
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text(
                "INSERT INTO rotation (tenant_id, mission_id, sequence, vehicle_id, driver_id, "
                "loading_started_at, loaded_at, unloading_started_at, unloaded_at, status) "
                "SELECT tenant_id, mission_id, :sequence, vehicle_id, driver_id, :start, "
                "CAST(:start AS timestamptz) + interval '1 minute', "
                "CAST(:stop AS timestamptz) - interval '1 minute', :stop, 'COMPLETED' "
                "FROM mission WHERE mission_id = :mission"
            ),
            [
                {
                    "mission": UUID(mission["mission_id"]),
                    "sequence": 100 + i,
                    "start": DAY + timedelta(hours=i),
                    "stop": DAY + timedelta(hours=i, minutes=duration),
                }
                for i, duration in enumerate(minutes)
            ],
        )
        db.commit()
    return str(mission["mission_id"])


def _read(client: TestClient, headers: dict[str, str], **params: object) -> dict[str, Any]:
    response = client.get(URL, headers=headers, params={**PERIOD, **params})
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_usual_duration_spread_and_unusual_rotation(client: TestClient, w: World) -> None:  # noqa: F811
    # 11 rotations : médiane 30 min, quartiles 28,5 et 31,5 ; une seule à 240 min.
    mission = _route(client, w, [26, 27, 28, 29, 29, 30, 31, 31, 32, 33, 240])
    body = _read(client, w.ops.headers)
    (route,) = body["routes"]
    assert (route["rotations"], route["median_seconds"], route["unusual_rotations"]) == (11, 1800, 1)
    assert (route["lower_quartile_seconds"], route["upper_quartile_seconds"]) == (1710, 1890)
    assert body["unusual_total"] == 1
    (unusual,) = body["unusual"]
    assert (unusual["mission_id"], unusual["sequence"]) == (mission, 110)
    assert (unusual["duration_seconds"], unusual["median_seconds"]) == (14_400, 1800)
    assert [unusual[k] for k in ("loading_seconds", "haul_seconds", "unloading_seconds")] == [60, 14_280, 60]
    # Minimisation : ni conducteur ni engin ne sont renvoyés.
    assert not {"driver_id", "vehicle_id"} & set(unusual)


def test_small_gap_on_a_regular_route_is_not_reported(client: TestClient, w: World) -> None:  # noqa: F811
    _route(client, w, [30] * 11 + [40])  # écart interquartile nul, mais 1,33 fois la médiane seulement
    body = _read(client, w.ops.headers)
    assert (body["routes"][0]["median_seconds"], body["unusual_total"], body["unusual"]) == (1800, 0, [])


def test_too_few_rotations_give_no_statistic(client: TestClient, w: World) -> None:  # noqa: F811
    _route(client, w, [30] * 8 + [300, 2, 3])  # 9 retenues, 2 trop courtes pour être plausibles
    body = _read(client, w.ops.headers)
    (route,) = body["routes"]
    assert (route["rotations"], body["excluded_short"], body["minimum_rotations"]) == (9, 2, 10)
    assert route["median_seconds"] is None
    assert route["unusual_rotations"] is None
    assert body["unusual"] == []


def test_routes_are_never_mixed_and_scope_is_respected(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    _route(client, w, [30] * 10)
    _route(client, w, [90] * 12, site="S2")  # habituel ici, inhabituel sur l'autre trajet
    body = _read(client, w.ops.headers)
    assert [(r["rotations"], r["median_seconds"]) for r in body["routes"]] == [(12, 5400), (10, 1800)]
    assert body["unusual_total"] == 0
    only = _read(client, w.ops.headers, site_id=str(w.t.sites["S2"]))
    assert [r["site_id"] for r in only["routes"]] == [str(w.t.sites["S2"])]
    local = api.user(w.t, "OPS_MANAGER", "SITE", "S1")
    assert [r["site_id"] for r in _read(client, local.headers)["routes"]] == [str(w.t.sites["S1"])]
    assert _read(client, local.headers, site_id=str(w.t.sites["S2"]))["routes"] == []
    assert _read(client, api.user(api.tenant(), "OPS_MANAGER").headers)["routes"] == []


def test_period_is_validated_and_empty_period_is_empty(client: TestClient, w: World) -> None:  # noqa: F811
    _route(client, w, [30] * 10)
    assert _read(client, w.ops.headers, period_start="2026-12-05T00:00:00Z")["routes"] == []
    for start in ("2026-12-08T00:00:00Z", "2026-01-01T00:00:00Z"):
        assert (
            client.get(URL, headers=w.ops.headers, params={**PERIOD, "period_start": start}).status_code
            == 422
        )


def test_quartiles_are_computed_once_per_request() -> None:
    """Constaté en charge : sans cela, ils étaient recalculés pour chaque rotation (20 s pour 10 000)."""
    for query in (cycle_statistics._ROUTES, cycle_statistics._UNUSUAL):
        for part in ("cycle", "quartile", "unusual"):
            assert f"{part} AS MATERIALIZED (" in query.text


def test_zero_minimum_cycle_setting_never_yields_a_zero_usual_duration(
    client: TestClient,
    w: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lot 13 : MF_ROTATION_MIN_CYCLE=0 (réglage permis) ne doit ni planter ni afficher « 0 s habituel ».

    Une rotation de durée nulle (début du chargement = fin du déchargement) n'est jamais plausible : elle
    est écartée et annoncée comme trop courte, quel que soit le réglage.
    """
    monkeypatch.setattr(get_settings(), "rotation_min_cycle", timedelta(0))
    mission = _route(client, w, [30])
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text(
                "INSERT INTO rotation (tenant_id, mission_id, sequence, vehicle_id, driver_id, "
                "loading_started_at, loaded_at, unloading_started_at, unloaded_at, status) "
                "SELECT tenant_id, mission_id, :sequence, vehicle_id, driver_id, "
                ":at, :at, :at, :at, 'COMPLETED' "
                "FROM mission WHERE mission_id = :mission"
            ),
            [
                {"mission": UUID(mission), "sequence": 200 + i, "at": DAY + timedelta(hours=i)}
                for i in range(11)
            ],
        )
        db.commit()
    response = client.get(URL, headers=w.ops.headers, params=PERIOD)
    assert response.status_code == 200, response.text
    body = response.json()
    (route,) = body["routes"]
    assert (route["rotations"], route["median_seconds"], body["excluded_short"]) == (1, None, 11)
    assert body["unusual"] == []


def test_late_or_extreme_entry_is_a_fact_to_examine_not_a_confirmed_fault(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    """Lot 13 : un déchargement saisi des jours plus tard reste « à examiner » et ne fausse pas la médiane."""
    mission = _route(client, w, [30] * 10 + [3 * 24 * 60])
    body = _read(client, w.ops.headers)
    (route,) = body["routes"]
    assert (route["rotations"], route["median_seconds"], route["unusual_rotations"]) == (11, 1800, 1)
    (unusual,) = body["unusual"]
    assert (unusual["mission_id"], unusual["duration_seconds"]) == (mission, 3 * 24 * 3600)
    # Aucun champ de qualification (faute, cause, gravité, sanction) ni personne nommée.
    assert set(unusual) == {
        "mission_id",
        "sequence",
        "site_id",
        "origin_name",
        "destination_name",
        "unloaded_at",
        "duration_seconds",
        "median_seconds",
        "loading_seconds",
        "haul_seconds",
        "unloading_seconds",
    }


def test_exactly_minimum_rotations_is_enough_and_one_less_is_not(client: TestClient, w: World) -> None:  # noqa: F811
    _route(client, w, [30] * 10)
    _route(client, w, [30] * 9)
    body = _read(client, w.ops.headers)
    assert sorted((r["rotations"], r["median_seconds"]) for r in body["routes"]) == [(9, None), (10, 1800)]


def test_other_tenant_rotations_never_enter_the_statistics(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    _route(client, w, [30] * 10)
    foreign = api.tenant()
    foreign_ops = api.user(foreign, "OPS_MANAGER")
    assert _read(client, foreign_ops.headers)["routes"] == []
    assert [r["rotations"] for r in _read(client, w.ops.headers)["routes"]] == [10]


def test_period_without_timezone_is_refused(client: TestClient, w: World) -> None:  # noqa: F811
    """Lot 13 : une borne sans fuseau serait interprétée différemment selon le serveur ; elle est refusée."""
    response = client.get(
        URL, headers=w.ops.headers, params={**PERIOD, "period_start": "2026-12-01T00:00:00"}
    )
    assert response.status_code == 422
