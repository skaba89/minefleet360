"""P9-14 : classement des suggestions de dispatching (lecture seule, données fictives).

Couvre le classement réel par la route : distance depuis une position GPS FRAÎCHE seulement
(position ancienne, d'un autre site ou d'horloge suspecte jamais utilisée), capacité vérifiée ou
« non vérifiée », charge de travail récente, stratégie de référence, cloisonnement et absence
d'écriture. Coordonnées et numéros de parc inventés pour le test.
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.dispatch.suggestions import (
    DISTANCE_CLOCK_SKEW,
    DISTANCE_NO_POSITION,
    DISTANCE_NO_REFERENCE,
    DISTANCE_OTHER_SITE,
    DISTANCE_STALE,
    ETA_UNAVAILABLE,
)
from tests.conftest import API, Api
from tests.test_assignment import World, w  # noqa: F401  (fixture w)
from tests.test_dispatch import _assignment, _event, _mission, _refs
from tests.test_dispatch_recommendation_guarantees import _count

# Point de référence fictif du site S1 et positions fictives autour.
REF = (10.0, -12.0)
NEAR = (10.001, -12.0)  # ≈ 111 m
FAR = (10.02, -12.0)  # ≈ 2,2 km


def _sql(w: World, statement: str, params: dict[str, object]) -> None:  # noqa: F811
    engine = create_engine(get_settings().database_url())
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(w.t.tenant_id)})
            conn.execute(text(statement), params)
    finally:
        engine.dispose()


def _site_reference(w: World, site: str = "S1") -> None:  # noqa: F811
    _sql(
        w,
        "UPDATE site SET location = ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography "
        "WHERE tenant_id = :t AND site_id = :s",
        {"lat": REF[0], "lon": REF[1], "t": w.t.tenant_id, "s": w.t.sites[site]},
    )


def _vehicle_facts(w: World, vehicle: str, fleet: str, rated: int | None = None) -> None:  # noqa: F811
    _sql(
        w,
        "UPDATE vehicle SET fleet_number = :f, rated_payload_kg = :r "
        "WHERE tenant_id = :t AND vehicle_id = :v",
        {"f": fleet, "r": rated, "t": w.t.tenant_id, "v": vehicle},
    )


def _position(
    w: World,  # noqa: F811
    vehicle: str,
    at: tuple[float, float],
    age: timedelta,
    site: str = "S1",
    skew: bool | None = None,
) -> None:
    recorded = datetime.now(UTC) - age
    _sql(
        w,
        "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, longitude, "
        "speed_kmh, recorded_at, received_at, clock_skew_suspect) "
        "VALUES (:t, :v, :s, :d, :lat, :lon, 30, :at, :at, :skew)",
        {
            "t": w.t.tenant_id,
            "v": vehicle,
            "s": w.t.sites[site],
            "d": "fictif-" + uuid.uuid4().hex,
            "lat": at[0],
            "lon": at[1],
            "at": recorded,
            "skew": skew,
        },
    )


def _get(client: TestClient, w: World, headers: dict[str, str] | None = None, **params: object) -> dict:  # type: ignore[type-arg]  # noqa: F811
    resp = client.get(
        f"{API}/sites/{w.t.sites['S1']}/dispatch/suggestions", headers=headers or w.ops.headers, params=params
    )
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _by_fleet(body: dict) -> dict[str, dict]:  # type: ignore[type-arg]
    return {s["fleet_number"]: s for s in body["suggestions"]}


def test_fresh_gps_distance_ranks_and_baseline_is_reported(client: TestClient, w: World) -> None:  # noqa: F811
    _site_reference(w)
    a, b, c = (_assignment(client, w) for _ in range(3))
    for item, fleet in ((a, "T-A1"), (b, "T-B2"), (c, "T-C3")):
        _vehicle_facts(w, item["vehicle_id"], fleet)
    _position(w, a["vehicle_id"], FAR, timedelta(seconds=30))
    _position(w, b["vehicle_id"], NEAR, timedelta(seconds=30))
    # T-C3 : position proche mais ancienne (> 2 min) → non utilisée, jamais remplacée par une estimation.
    _position(w, c["vehicle_id"], REF, timedelta(minutes=10))
    before = {t: _count(w, t) for t in ("vehicle_assignment", "mission", "audit_event", "fleet_gps_position")}

    body = _get(client, w)
    assert [s["fleet_number"] for s in body["suggestions"]] == ["T-B2", "T-A1", "T-C3"]
    assert [s["rank"] for s in body["suggestions"]] == [1, 2, 3]
    assert [s["baseline_rank"] for s in body["suggestions"]] == [2, 1, 3]
    assert "premier engin disponible par numéro de parc" in body["baseline_strategy"]
    assert body["baseline_comparison"].startswith("2 suggestion(s) sur 3 changent de rang")
    assert "Aucun gain opérationnel" in body["baseline_comparison"]
    near, far, stale = (_by_fleet(body)[f] for f in ("T-B2", "T-A1", "T-C3"))
    assert 100 <= near["distance_m"] <= 125 and 2100 <= far["distance_m"] <= 2300
    assert near["gps_age_seconds"] is not None and near["distance_unavailable_reason"] is None
    assert stale["distance_m"] is None and stale["gps_age_seconds"] is None
    assert stale["distance_unavailable_reason"] == DISTANCE_STALE
    assert DISTANCE_STALE in stale["constraints_not_evaluated"]
    for s in body["suggestions"]:
        assert s["eta_seconds"] is None and s["eta_unavailable_reason"] == ETA_UNAVAILABLE
        assert s["requires_human_validation"] is True
        codes = {k["code"]: k for k in s["criteria"]}
        assert codes["DISTANCE"]["used_for_ranking"] is True
        assert codes["TRAVEL_TIME"]["verified"] is False and codes["TRAVEL_TIME"]["value"] is None
        assert codes["CAPACITY"]["verified"] is False  # aucune charge prévue saisie
    assert {k["code"]: k for k in stale["criteria"]}["DISTANCE"]["verified"] is False
    # Lecture seule : rien n'est écrit, pas même un journal d'audit.
    assert {t: _count(w, t) for t in before} == before


def test_unusable_positions_are_never_used(client: TestClient, w: World) -> None:  # noqa: F811
    a, b, c = (_assignment(client, w) for _ in range(3))
    _vehicle_facts(w, a["vehicle_id"], "U-1")
    _vehicle_facts(w, b["vehicle_id"], "U-2")
    _vehicle_facts(w, c["vehicle_id"], "U-3")
    _position(w, a["vehicle_id"], NEAR, timedelta(seconds=20))
    # Sans point de référence du site, aucune distance n'est calculée.
    assert _by_fleet(_get(client, w))["U-1"]["distance_unavailable_reason"] == DISTANCE_NO_REFERENCE

    _site_reference(w)
    _position(w, b["vehicle_id"], NEAR, timedelta(seconds=20), site="S2")
    _position(w, c["vehicle_id"], NEAR, timedelta(seconds=20), skew=True)
    out = _by_fleet(_get(client, w))
    assert out["U-1"]["distance_m"] is not None and out["U-1"]["rank"] == 1
    assert out["U-2"]["distance_unavailable_reason"] == DISTANCE_OTHER_SITE
    assert out["U-3"]["distance_unavailable_reason"] == DISTANCE_CLOCK_SKEW
    assert out["U-2"]["distance_m"] is None and out["U-3"]["distance_m"] is None


def test_capacity_checked_only_when_known_and_insufficient_is_excluded(
    client: TestClient,
    w: World,  # noqa: F811
) -> None:
    small, unknown, big = (_assignment(client, w) for _ in range(3))
    _vehicle_facts(w, small["vehicle_id"], "K-1", rated=20_000)
    _vehicle_facts(w, unknown["vehicle_id"], "K-2", rated=None)
    _vehicle_facts(w, big["vehicle_id"], "K-3", rated=60_000)

    without = _get(client, w)
    assert [s["fleet_number"] for s in without["suggestions"]] == ["K-1", "K-2", "K-3"]
    assert {s["capacity"] for s in without["suggestions"]} == {"NOT_REQUESTED"}
    assert without["payload_kg"] is None

    body = _get(client, w, payload_kg=30_000)
    assert body["payload_kg"] == 30_000
    assert [s["fleet_number"] for s in body["suggestions"]] == ["K-3", "K-2"]
    k3, k2 = body["suggestions"]
    assert k3["capacity"] == "SUFFICIENT" and k2["capacity"] == "UNKNOWN"
    assert any("Capacité nominale de l'engin suffisante" in c for c in k3["constraints_met"])
    assert any("capacité nominale de l'engin non renseignée" in c for c in k2["constraints_not_evaluated"])
    [excluded] = [e for e in body["excluded"] if e["vehicle_assignment_id"] == small["vehicle_assignment_id"]]
    assert excluded["reasons"] == ["Capacité nominale insuffisante : 20000 kg < 30000 kg prévus"]

    bad = client.get(
        f"{API}/sites/{w.t.sites['S1']}/dispatch/suggestions", headers=w.ops.headers, params={"payload_kg": 0}
    )
    assert bad.status_code == 422


def test_recent_workload_breaks_ties(client: TestClient, w: World) -> None:  # noqa: F811
    worked, rested = _assignment(client, w), _assignment(client, w)
    _vehicle_facts(w, worked["vehicle_id"], "W-1")
    _vehicle_facts(w, rested["vehicle_id"], "W-2")
    assert [s["fleet_number"] for s in _get(client, w)["suggestions"]] == ["W-1", "W-2"]

    mission = _mission(client, w, worked, _refs(client, w))
    assert mission.status_code == 201, mission.text
    for event in (
        "DEPARTED",
        "ARRIVED_LOADING",
        "LOADED",
        "ARRIVED_UNLOADING",
        "UNLOADED",
        "ARRIVED_LOADING",
        "LOADED",
        "ARRIVED_UNLOADING",
        "COMPLETED",
    ):
        assert _event(client, w, mission.json()["mission_id"], event).status_code == 200, event

    out = _get(client, w)
    assert [s["fleet_number"] for s in out["suggestions"]] == ["W-2", "W-1"]
    assert [s["recent_missions"] for s in out["suggestions"]] == [0, 1]
    assert [s["baseline_rank"] for s in out["suggestions"]] == [2, 1]


def test_no_gps_position_and_foreign_tenant_data_stay_out(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    _site_reference(w)
    mine = _assignment(client, w)
    _vehicle_facts(w, mine["vehicle_id"], "I-1")
    body = _get(client, w, headers=w.dispatcher.headers)
    [only] = body["suggestions"]
    assert only["distance_unavailable_reason"] == DISTANCE_NO_POSITION and only["rank"] == 1

    other = api.tenant()
    foreign_ops = api.user(other, "OPS_MANAGER")
    foreign = client.get(f"{API}/sites/{w.t.sites['S1']}/dispatch/suggestions", headers=foreign_ops.headers)
    assert foreign.status_code == 404 and "I-1" not in foreign.text
