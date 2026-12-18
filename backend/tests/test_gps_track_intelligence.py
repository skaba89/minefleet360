"""P9-15 : arrêts atypiques, temps par zone et qualité des points sur `GET /vehicles/{id}/gps/track`.

Vérifie aussi que les zones d'une autre société ou d'un autre site ne nourrissent jamais l'analyse, et que
l'accès reste refusé hors périmètre (autre société, autre site).
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from tests.conftest import API, Api, TenantFixture

LOAD = [(-13.710, 9.500), (-13.700, 9.500), (-13.700, 9.510), (-13.710, 9.510)]
FORBIDDEN = [(-13.690, 9.500), (-13.680, 9.500), (-13.680, 9.510), (-13.690, 9.510)]
# Couvre les deux zones : posée par une autre société et sur un autre site, elle ne doit jamais apparaître.
WIDE = [(-13.720, 9.490), (-13.670, 9.490), (-13.670, 9.520), (-13.720, 9.520)]


def _vehicle(client: TestClient, t: TenantFixture) -> str:
    category = client.get(f"{API}/vehicle-categories", headers=t.admin.headers).json()[0][
        "vehicle_category_id"
    ]
    resp = client.post(
        f"{API}/vehicles",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites["S1"]),
            "vehicle_category_id": category,
            "fleet_number": f"I-{uuid.uuid4().hex[:6]}",
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["vehicle_id"])


def _fence(client: TestClient, t: TenantFixture, site: str, kind: str, coordinates) -> str:  # type: ignore[no-untyped-def]
    resp = client.post(
        f"{API}/geofences",
        headers=t.admin.headers,
        json={
            "site_id": str(t.sites[site]),
            "code": f"{kind[:4]}-{uuid.uuid4().hex[:5]}",
            "name": f"Zone {kind}",
            "kind": kind,
            "coordinates": coordinates,
        },
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["site_geofence_id"])


def _insert(t: TenantFixture, vehicle: str, rows: list[dict[str, object]]) -> None:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
            conn.execute(
                text(
                    "INSERT INTO fleet_gps_position (tenant_id, vehicle_id, site_id, device_id, latitude, "
                    "longitude, accuracy_m, recorded_at, received_at, clock_skew_suspect) VALUES (:tenant, "
                    ":vehicle, :site, :device, :lat, :lon, 10, :at, :at, :skew)"
                ),
                [
                    {
                        "tenant": str(t.tenant_id),
                        "vehicle": vehicle,
                        "site": str(t.sites["S1"]),
                        "device": "traceur-fictif",
                        "skew": False,
                        **r,
                    }
                    for r in rows
                ],
            )
    finally:
        engine.dispose()


def test_track_zone_times_atypical_stops_and_point_quality(api: Api, client: TestClient) -> None:
    t, other = api.tenant(), api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    ops_s2 = api.user(t, "OPS_MANAGER", "SITE", "S2")
    other_ops = api.user(other, "OPS_MANAGER")
    vehicle = _vehicle(client, t)
    loading = _fence(client, t, "S1", "LOADING_AREA", LOAD)
    forbidden = _fence(client, t, "S1", "RESTRICTED", FORBIDDEN)
    foreign_site = _fence(client, t, "S2", "LOADING_AREA", WIDE)
    foreign_tenant = _fence(client, other, "S1", "LOADING_AREA", WIDE)

    t0 = datetime.now(UTC) - timedelta(hours=2)
    rows: list[dict[str, object]] = []
    # Attente de 20 min dans la zone de chargement.
    rows += [{"lat": 9.505, "lon": -13.705, "at": t0 + timedelta(minutes=m)} for m in range(0, 21, 2)]
    # Trajet puis arrêt de 22 min dans la zone interdite.
    rows.append({"lat": 9.505, "lon": -13.695, "at": t0 + timedelta(minutes=22)})
    rows += [{"lat": 9.505, "lon": -13.685, "at": t0 + timedelta(minutes=m)} for m in range(24, 45, 2)]
    # Même instant par un second équipement : doublon marqué, non compté.
    rows.append(
        {"lat": 9.5051, "lon": -13.685, "at": t0 + timedelta(minutes=44), "device": "telephone-fictif"}
    )
    # Horloge suspecte à l'ingestion : point gardé, marqué comme tel.
    rows.append({"lat": 9.505, "lon": -13.685, "at": t0 + timedelta(minutes=46), "skew": True})
    _insert(t, vehicle, rows)

    params = {
        "from": (t0 - timedelta(minutes=5)).isoformat(),
        "to": (t0 + timedelta(minutes=90)).isoformat(),
        "purpose": "OPERATIONS_REVIEW",
    }
    resp = client.get(f"{API}/vehicles/{vehicle}/gps/track", headers=ops.headers, params=params)
    assert resp.status_code == 200, resp.text
    track = resp.json()

    assert [p["quality"] for p in track["points"]].count("DUPLICATE_TIME") == 1
    assert track["ignored_points"] == 1
    assert track["clock_suspect_points"] == 1
    assert [p["clock_skew_suspect"] for p in track["points"]].count(True) == 1
    # Positions renvoyées telles que mesurées : aucune ajoutée, aucune déplacée.
    assert len(track["points"]) == len(rows)
    assert {(p["latitude"], p["longitude"]) for p in track["points"]} == {(r["lat"], r["lon"]) for r in rows}

    assert track["stop_classification"] == "AVAILABLE"
    [first, second] = track["stops"]
    assert first["geofence_ids"] == [loading] and first["atypical"] is False
    assert second["geofence_ids"] == [forbidden]
    assert second["atypical_reasons"] == ["OUTSIDE_OPERATIONAL_ZONES", "RESTRICTED_ZONE"]

    zones = {z["site_geofence_id"]: z for z in track["zone_times"]}
    # Isolation : ni la zone d'un autre site ni celle d'une autre société ne nourrit l'analyse.
    assert set(zones) == {loading, forbidden}
    assert foreign_site not in zones and foreign_tenant not in zones
    assert zones[loading]["visits"] == 1 and zones[loading]["measured_minutes"] == 20.0
    assert zones[loading]["stopped_minutes"] == 20.0 and zones[loading]["inside_at_window_start"] is True
    assert zones[forbidden]["inside_at_window_end"] is True and zones[forbidden]["unmeasured_minutes"] == 0.0
    assert not any("eta" in key.split("_") or "arrival" in key for key in track)

    # Périmètre : autre site et autre société ne lisent rien (404, pas de fuite d'existence).
    for headers in (ops_s2.headers, other_ops.headers):
        denied = client.get(f"{API}/vehicles/{vehicle}/gps/track", headers=headers, params=params)
        assert denied.status_code == 404, denied.text
        assert "zone_times" not in denied.text


def test_stop_outside_zones_is_not_judged_without_operational_zone(api: Api, client: TestClient) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    vehicle = _vehicle(client, t)
    t0 = datetime.now(UTC) - timedelta(hours=2)
    _insert(
        t, vehicle, [{"lat": 9.6, "lon": -13.6, "at": t0 + timedelta(minutes=m)} for m in range(0, 21, 5)]
    )
    resp = client.get(
        f"{API}/vehicles/{vehicle}/gps/track",
        headers=ops.headers,
        params={"from": t0.isoformat(), "to": (t0 + timedelta(hours=1)).isoformat(), "purpose": "SECURITY"},
    )
    assert resp.status_code == 200, resp.text
    track = resp.json()
    assert track["stop_classification"] == "NO_OPERATIONAL_ZONE"
    assert [(s["minutes"], s["atypical_reasons"]) for s in track["stops"]] == [(20, [])]
    assert track["zone_times"] == []
