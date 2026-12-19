"""P12-14 : bords de l'analyse de trajet sur `GET /vehicles/{id}/gps/track` (PostGIS, RLS forcée).

- une position mise en quarantaine (horodatage futur refusé) ne nourrit jamais le trajet ;
- un arrêt et un temps de zone qui traversent minuit **heure du site** (fuseau non UTC) restent d'un seul
  tenant, calculés sur les instants UTC, sans découpage ni décalage ;
- un trou de réception coupe l'arrêt et n'est jamais compté comme temps mesuré ;
- périmètre : société différente, site hors portée, engin d'une autre société (IDOR) → 404 ;
- filtre `site_id` (flux de zone, zones, dernières positions, flux SSE) : site inexistant, d'une autre société
  ou hors des sites autorisés → 404 au corps identique (P12-14b).

Fixtures synthétiques uniquement (coordonnées et équipements fictifs).
"""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from tests.conftest import API, Account, Api, TenantFixture
from tests.test_gps_track_intelligence import LOAD, _fence, _insert, _vehicle

SITE_TZ = "Asia/Kolkata"  # UTC+05:30 : minuit local ≠ minuit UTC


def _sql(t: TenantFixture, statement: str, params: dict[str, object]) -> None:
    engine = create_engine(get_settings().database_url(), pool_size=1, max_overflow=0)
    try:
        with engine.begin() as conn:
            conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(t.tenant_id)})
            conn.execute(text(statement), params)
    finally:
        engine.dispose()


def _last_local_midnight(now: datetime) -> datetime:
    """Dernier minuit du site laissant 40 min de positions avant l'instant présent."""
    local = now.astimezone(ZoneInfo(SITE_TZ))
    midnight = datetime.combine(local.date(), time(0), ZoneInfo(SITE_TZ))
    if now - midnight < timedelta(minutes=40):
        midnight = datetime.combine(local.date() - timedelta(days=1), time(0), ZoneInfo(SITE_TZ))
    return midnight.astimezone(UTC)


def test_track_across_site_midnight_excludes_quarantine(api: Api, client: TestClient) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    _sql(
        t,
        "UPDATE site SET timezone = :tz WHERE site_id = CAST(:s AS uuid)",
        {"tz": SITE_TZ, "s": str(t.sites["S1"])},
    )
    vehicle = _vehicle(client, t)
    loading = _fence(client, t, "S1", "LOADING_AREA", LOAD)
    midnight = _last_local_midnight(datetime.now(UTC))
    start = midnight - timedelta(minutes=15)

    # Immobile en zone de chargement de 23:45 à 00:20 heure du site (35 min), une position toutes les 5 min.
    rows: list[dict[str, object]] = [
        {"lat": 9.505, "lon": -13.705, "at": start + timedelta(minutes=m)} for m in range(0, 36, 5)
    ]
    _insert(t, vehicle, rows)
    # Position refusée pour horodatage futur (reçue 30 min avant son heure de mesure), parquée en quarantaine,
    # loin de la zone : si elle nourrissait le trajet, elle couperait l'arrêt et ajouterait de la distance.
    _sql(
        t,
        "INSERT INTO fleet_gps_quarantined_position (tenant_id, vehicle_id, site_id, device_id, latitude, "
        "longitude, accuracy_m, recorded_at, received_at) VALUES (CAST(:t AS uuid), CAST(:v AS uuid), "
        "CAST(:s AS uuid), 'traceur-fictif', 9.60, -13.60, 5, :at, :rx)",
        {
            "t": str(t.tenant_id),
            "v": vehicle,
            "s": str(t.sites["S1"]),
            "at": start + timedelta(minutes=17),
            "rx": start + timedelta(minutes=17) - timedelta(minutes=30),
        },
    )

    params = {
        "from": (start - timedelta(minutes=5)).isoformat(),
        "to": (start + timedelta(minutes=40)).isoformat(),
        "purpose": "OPERATIONS_REVIEW",
    }
    resp = client.get(f"{API}/vehicles/{vehicle}/gps/track", headers=ops.headers, params=params)
    assert resp.status_code == 200, resp.text
    track = resp.json()

    # Quarantaine exclue : seules les positions retenues en base de rétention sont relues.
    assert len(track["points"]) == len(rows)
    assert all(abs(p["latitude"] - 9.505) < 1e-9 for p in track["points"])
    assert track["distance_km"] == 0.0 and track["ignored_points"] == 0

    # Minuit du site traversé : un seul arrêt de 35 min et un seul passage en zone, instants UTC inchangés.
    [stop] = track["stops"]
    assert stop["minutes"] == 35
    assert datetime.fromisoformat(stop["start"]) == start
    assert datetime.fromisoformat(stop["end"]) == start + timedelta(minutes=35)
    [zone] = track["zone_times"]
    assert zone["site_geofence_id"] == loading
    assert (zone["visits"], zone["measured_minutes"], zone["stopped_minutes"]) == (1, 35.0, 35.0)
    assert zone["inside_at_window_start"] is True and zone["inside_at_window_end"] is True
    assert track["gaps"] == []


def test_signal_gap_cuts_stop_and_zone_time_is_not_counted(api: Api, client: TestClient) -> None:
    t = api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    vehicle = _vehicle(client, t)
    loading = _fence(client, t, "S1", "LOADING_AREA", LOAD)
    t0 = datetime.now(UTC) - timedelta(hours=3)
    minutes = [0, 5, 10, 15, 20, 60, 65]  # trou de 40 min entre 20 et 60
    _insert(t, vehicle, [{"lat": 9.505, "lon": -13.705, "at": t0 + timedelta(minutes=m)} for m in minutes])
    resp = client.get(
        f"{API}/vehicles/{vehicle}/gps/track",
        headers=ops.headers,
        params={"from": t0.isoformat(), "to": (t0 + timedelta(hours=2)).isoformat(), "purpose": "SECURITY"},
    )
    assert resp.status_code == 200, resp.text
    track = resp.json()
    # Arrêt de 20 min avant le trou ; les 5 min après le trou n'atteignent pas la durée de travail (15 min).
    assert [s["minutes"] for s in track["stops"]] == [20]
    assert [g["minutes"] for g in track["gaps"]] == [40]
    [zone] = track["zone_times"]
    assert zone["site_geofence_id"] == loading
    measured = (zone["measured_minutes"], zone["unmeasured_minutes"], zone["stopped_minutes"])
    assert measured == (25.0, 40.0, 20.0)


def test_track_scope_and_idor_never_leak(api: Api, client: TestClient) -> None:
    t, other = api.tenant(), api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    ops_s2 = api.user(t, "OPS_MANAGER", "SITE", "S2")
    other_ops = api.user(other, "OPS_MANAGER")
    vehicle = _vehicle(client, t)
    _fence(client, t, "S1", "LOADING_AREA", LOAD)
    t0 = datetime.now(UTC) - timedelta(hours=2)
    # Hors zone, entrée dans la zone de chargement, sortie : deux événements pour la société propriétaire.
    rows: list[dict[str, object]] = [{"lat": 9.495, "lon": -13.705, "at": t0}]
    rows += [{"lat": 9.505, "lon": -13.705, "at": t0 + timedelta(minutes=m)} for m in range(2, 21, 3)]
    rows.append({"lat": 9.495, "lon": -13.705, "at": t0 + timedelta(minutes=22)})
    _insert(t, vehicle, rows)
    params = {"from": t0.isoformat(), "to": (t0 + timedelta(hours=1)).isoformat(), "purpose": "SECURITY"}
    feed_params = {**params, "site_id": str(t.sites["S1"])}
    owner_feed = client.get(f"{API}/gps/geofence-events", headers=ops.headers, params=feed_params)
    assert owner_feed.status_code == 200, owner_feed.text
    assert [e["event_type"] for e in owner_feed.json()] == ["ENTER", "EXIT"]

    # Site hors portée, autre société (identifiant d'engin connu : IDOR) : 404 sans fuite d'existence.
    for headers in (ops_s2.headers, other_ops.headers):
        denied = client.get(f"{API}/vehicles/{vehicle}/gps/track", headers=headers, params=params)
        assert denied.status_code == 404, denied.text
        assert "stops" not in denied.text and "zone_times" not in denied.text
    # Flux de zone (P12-14b) : site inexistant, d'une autre société ou hors des sites autorisés → même 404
    # que la route de trajet, corps identique (pas d'oracle d'existence, jamais une liste vide trompeuse).
    feed = "/gps/geofence-events"
    _assert_same_404_for_foreign_sites(client, t, other, ops, ops_s2, other_ops, feed, params)


def _strip(body: dict[str, object]) -> dict[str, object]:
    return {k: v for k, v in body.items() if k != "request_id"}


def _assert_same_404_for_foreign_sites(
    client: TestClient,
    t: TenantFixture,
    other: TenantFixture,
    ops: Account,
    ops_s2: Account,
    other_ops: Account,
    path: str,
    params: dict[str, str],
) -> None:
    """Règle commune MATRICE_RBAC §1.1.6 sur un filtre `site_id` de requête : 404 identique partout."""
    unknown_site = "00000000-0000-4000-8000-000000000000"
    cases = {
        "inexistant (portée société)": (ops.headers, unknown_site),
        "autre société (portée société)": (ops.headers, str(other.sites["S1"])),
        "hors des sites autorisés": (ops_s2.headers, str(t.sites["S1"])),
        "site de A vu depuis B": (other_ops.headers, str(t.sites["S1"])),
        "inexistant (portée site)": (ops_s2.headers, unknown_site),
    }
    bodies: dict[str, dict[str, object]] = {}
    for label, (headers, site) in cases.items():
        resp = client.get(f"{API}{path}", headers=headers, params={**params, "site_id": site})
        assert resp.status_code == 404, (path, label, resp.text)
        bodies[label] = _strip(resp.json())
    assert len({repr(b) for b in bodies.values()}) == 1, (path, bodies)


def test_site_filters_of_gps_reads_answer_the_same_404(api: Api, client: TestClient) -> None:
    """P12-14b : autres lectures GPS filtrées par `site_id` de requête, même règle que le flux de zone."""
    t, other = api.tenant(), api.tenant()
    ops = api.user(t, "OPS_MANAGER")
    ops_s2 = api.user(t, "OPS_MANAGER", "SITE", "S2")
    other_ops = api.user(other, "OPS_MANAGER")
    for path in ("/geofences", "/vehicles/gps/latest"):
        own = client.get(f"{API}{path}", headers=ops.headers, params={"site_id": str(t.sites["S1"])})
        assert own.status_code == 200, (path, own.text)
        _assert_same_404_for_foreign_sites(client, t, other, ops, ops_s2, other_ops, path, {})
    # Flux SSE : le refus intervient avant tout démarrage du streaming.
    for headers, site in (
        (ops.headers, str(other.sites["S1"])),
        (ops.headers, "00000000-0000-4000-8000-000000000000"),
        (ops_s2.headers, str(t.sites["S1"])),
    ):
        stream = client.stream("GET", f"{API}/vehicles/gps/stream", headers=headers, params={"site_id": site})
        with stream as r:
            assert r.status_code == 404, site
