"""P14-05 : cas GPS non couverts jusqu'ici, éprouvés par l'API réelle (PostGIS, RLS forcée).

- position imprécise (> 100 m) : jamais d'alerte de zone, ni comme mesure courante ni comme mesure
  précédente, et l'entrée réelle reste signalée à la première mesure précise ;
- changement de site d'un engin : le nouveau site ne lit pas le trajet relevé sur l'ancien ;
- rejeu d'un lot complet, même instant écrit dans un autre fuseau ;
- ordre d'arrivée sans effet sur le trajet, fenêtres contiguës à minuit du site sans perte ni doublon ;
- trace incomplète, états du signal, bornes de pagination.

Données synthétiques uniquement (coordonnées et équipements fictifs).
"""

import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from tests.conftest import API, Api
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_gps_advanced import _insert
from tests.test_gps_alerts import _alerts, _installed_since, _tracker
from tests.test_gps_track_edges import SITE_TZ, _last_local_midnight, _sql

BOUNDARY = [(-12.10, 9.90), (-11.90, 9.90), (-11.90, 10.10), (-12.10, 10.10)]
RESTRICTED = [(-12.02, 9.98), (-11.98, 9.98), (-11.98, 10.02), (-12.02, 10.02)]


def _zones(client: TestClient, world: World) -> None:
    for code, kind, ring in (("LIMITE", "SITE_BOUNDARY", BOUNDARY), ("INTERDIT", "RESTRICTED", RESTRICTED)):
        made = client.post(
            f"{API}/geofences",
            headers=world.ops.headers,
            json={
                "site_id": str(world.t.sites["S1"]),
                "code": code,
                "name": f"Zone {code}",
                "kind": kind,
                "coordinates": ring,
            },
        )
        assert made.status_code == 201, made.text


def _provision(client: TestClient, world: World, vehicle: str) -> tuple[str, dict[str, str]]:
    device = "fictif-" + uuid.uuid4().hex
    created = client.post(
        f"{API}/vehicles/{vehicle}/gps/tracker", headers=world.ops.headers, json={"device_id": device}
    )
    assert created.status_code == 201, created.text
    return device, {"Authorization": f"Bearer {created.json()['token']}"}


def _track(client: TestClient, headers: dict[str, str], vehicle: str, start: datetime, end: datetime) -> dict:  # type: ignore[type-arg]
    resp = client.get(
        f"{API}/vehicles/{vehicle}/gps/track",
        headers=headers,
        params={"from": start.isoformat(), "to": end.isoformat(), "purpose": "OPERATIONS_REVIEW"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()  # type: ignore[no-any-return]


def _instants(track: dict) -> list[datetime]:  # type: ignore[type-arg]
    return [datetime.fromisoformat(p["recorded_at"]) for p in track["points"]]


def test_imprecise_position_never_raises_zone_alert(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    _zones(client, w)
    device, headers = _provision(client, w, vehicle)
    # Une mesure toutes les 5 min : déplacements réalistes (D2 : un saut impossible n'ouvre aucune alerte).
    start = datetime.now(UTC) - timedelta(hours=1)
    _installed_since(w.t.tenant_id, device, start - timedelta(minutes=1))

    def send(sequence: int, lat: float, lon: float, accuracy: float | None) -> None:
        body = {
            "device_id": device,
            "sequence": sequence,
            "latitude": lat,
            "longitude": lon,
            "accuracy_m": accuracy,
            "recorded_at": (start + timedelta(minutes=5 * sequence)).isoformat(),
        }
        sent = client.post(f"{API}/gps/telemetry", headers=headers, json=body)
        assert sent.status_code == 204, sent.text

    send(1, 10.05, -12.05, 8.0)  # dans la limite du site, hors zone interdite
    send(2, 10.00, -12.00, 5000.0)  # précision de 5 km : présence en zone interdite non établie
    send(3, 10.30, -12.30, 5000.0)  # idem pour la sortie du site
    assert _alerts(client, w.ops.headers) == []
    send(4, 10.05, -12.05, 100.0)  # retour précis (borne incluse) : l'engin n'a jamais quitté le site
    assert _alerts(client, w.ops.headers) == []
    # Une position imprécise ne masque pas l'entrée réelle, signalée à la première mesure précise.
    send(5, 10.00, -12.00, 5000.0)
    send(6, 10.00, -12.00, 8.0)
    (alert,) = _alerts(client, w.ops.headers)
    assert alert["kind"] == "RESTRICTED_ZONE_ENTRY"
    assert datetime.fromisoformat(alert["opened_at"]) == start + timedelta(minutes=30)
    # Les positions imprécises restent conservées telles que mesurées.
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        kept = db.execute(
            text("SELECT count(*) FROM fleet_gps_position WHERE accuracy_m = 5000")
        ).scalar_one()
    assert kept == 3


def test_track_of_moved_vehicle_hides_positions_of_former_site(
    client: TestClient,
    w: World,  # noqa: F811
    api: Api,
) -> None:
    vehicle = _vehicle(client, w)
    ops_s2 = api.user(w.t, "OPS_MANAGER", "SITE", "S2")
    t0 = datetime.now(UTC) - timedelta(hours=2)
    _insert(
        w.t, vehicle, [{"lat": 9.5, "lon": -13.7, "at": t0 + timedelta(minutes=m)} for m in (0, 5, 10, 15)]
    )
    current = client.get(f"{API}/vehicles/{vehicle}", headers=w.t.admin.headers)
    moved = client.patch(
        f"{API}/vehicles/{vehicle}",
        headers={**w.t.admin.headers, "If-Match": current.headers["ETag"]},
        json={"site_id": str(w.t.sites["S2"])},
    )
    assert moved.status_code == 200, moved.text
    end = t0 + timedelta(hours=1)
    # Lecteur limité au nouveau site : rien de l'ancien site, ni position, ni arrêt, ni dernière heure.
    before = _track(client, ops_s2.headers, vehicle, t0, end)
    assert before["points"] == [] and before["stops"] == []
    assert before["last_recorded_at"] is None and before["signal"] == "NONE"
    # Positions relevées sur le nouveau site : lisibles, seules.
    later = t0 + timedelta(minutes=30)
    _insert(w.t, vehicle, [{"lat": 9.7, "lon": -13.2, "at": later, "site": str(w.t.sites["S2"])}])
    after = _track(client, ops_s2.headers, vehicle, t0, end)
    assert _instants(after) == [later]
    # Portée société : l'historique complet reste lisible, non réécrit (RM-052).
    assert len(_track(client, w.ops.headers, vehicle, t0, end)["points"]) == 5


def test_replayed_batch_changes_nothing(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    device, headers = _provision(client, w, vehicle)
    start = datetime.now(UTC)
    batch = [
        {
            "device_id": device,
            "sequence": n,
            "latitude": 9.5 + n / 10_000,
            "longitude": -13.7,
            "accuracy_m": 8.0,
            "recorded_at": (start + timedelta(seconds=10 * n)).isoformat(),
        }
        for n in range(1, 6)
    ]
    window = (start - timedelta(minutes=1), start + timedelta(minutes=1))
    assert [client.post(f"{API}/gps/telemetry", headers=headers, json=b).status_code for b in batch] == [
        204
    ] * 5
    # Points datés de moins de deux minutes dans le futur : lus par l'API une fois l'instant atteint ; la
    # comparaison porte donc sur la dernière position, bornée à la tolérance.
    latest = client.get(f"{API}/vehicles/gps/latest", headers=w.ops.headers).json()
    first = _track(client, w.ops.headers, vehicle, *window)["last_recorded_at"]
    assert [client.post(f"{API}/gps/telemetry", headers=headers, json=b).status_code for b in batch] == [
        409
    ] * 5
    # Même instant écrit dans un autre fuseau, avec une séquence neuve : toujours un doublon.
    shifted = {
        **batch[-1],
        "sequence": 6,
        "recorded_at": (start + timedelta(seconds=50)).astimezone(timezone(timedelta(hours=5.5))).isoformat(),
    }
    assert client.post(f"{API}/gps/telemetry", headers=headers, json=shifted).status_code == 409
    assert client.get(f"{API}/vehicles/gps/latest", headers=w.ops.headers).json() == latest
    assert _track(client, w.ops.headers, vehicle, *window)["last_recorded_at"] == first
    # Le doublon n'a pas consommé la séquence 6 : la mesure suivante est acceptée avec elle.
    following = {**batch[-1], "sequence": 6, "recorded_at": (start + timedelta(seconds=60)).isoformat()}
    assert client.post(f"{API}/gps/telemetry", headers=headers, json=following).status_code == 204


def test_arrival_order_does_not_change_track(client: TestClient, w: World) -> None:  # noqa: F811
    ordered, shuffled = _vehicle(client, w), _vehicle(client, w)
    t0 = datetime.now(UTC) - timedelta(hours=2)
    rows: list[dict[str, object]] = [
        {"lat": 9.5 + n / 1000, "lon": -13.7, "at": t0 + timedelta(minutes=n)} for n in range(8)
    ]
    rows += [{"lat": 9.507, "lon": -13.7, "at": t0 + timedelta(minutes=m)} for m in (12, 17, 23, 60)]
    _insert(w.t, ordered, [{**r, "device": "traceur-ordre"} for r in rows])
    for i in (11, 3, 0, 7, 10, 1, 5, 9, 2, 8, 4, 6):
        _insert(w.t, shuffled, [{**rows[i], "device": "traceur-desordre"}])
    left, right = (
        _track(client, w.ops.headers, v, t0, t0 + timedelta(minutes=90)) for v in (ordered, shuffled)
    )
    for name in ("distance_km", "gaps", "stops", "ignored_points", "geofence_events", "last_recorded_at"):
        assert left[name] == right[name], name
    assert _instants(left) == _instants(right) == [r["at"] for r in rows]
    assert left["distance_km"] == pytest.approx(0.778, abs=0.002)
    assert [g["minutes"] for g in left["gaps"]] == [37]


def test_adjacent_windows_at_site_midnight_share_no_point(client: TestClient, w: World) -> None:  # noqa: F811
    _sql(
        w.t,
        "UPDATE site SET timezone = :tz WHERE site_id = CAST(:s AS uuid)",
        {"tz": SITE_TZ, "s": str(w.t.sites["S1"])},
    )
    vehicle = _vehicle(client, w)
    midnight = _last_local_midnight(datetime.now(UTC))
    minutes = list(range(-30, 31, 5))  # dont une mesure exactement à minuit du site
    _insert(
        w.t, vehicle, [{"lat": 9.5, "lon": -13.7, "at": midnight + timedelta(minutes=m)} for m in minutes]
    )
    span = timedelta(minutes=35)
    day_before = _track(client, w.ops.headers, vehicle, midnight - span, midnight)
    day_after = _track(client, w.ops.headers, vehicle, midnight, midnight + span)
    whole = _track(client, w.ops.headers, vehicle, midnight - span, midnight + span)
    # Fenêtre [début, fin[ : minuit appartient au jour qui commence, une seule fois.
    assert _instants(day_before) + _instants(day_after) == _instants(whole)
    assert _instants(day_after)[0] == midnight
    # L'intervalle à cheval sur minuit n'est attribué à aucune des deux journées, jamais inventé.
    assert [s["minutes"] for t in (day_before, day_after, whole) for s in t["stops"]] == [25, 30, 60]


def test_incomplete_tracks_and_signal_states(client: TestClient, w: World) -> None:  # noqa: F811
    now = datetime.now(UTC)
    expected = {1: "FRESH", 10: "STALE", 45: "LOST"}
    for age, state in expected.items():
        vehicle = _vehicle(client, w)
        at = now - timedelta(minutes=age)
        _insert(w.t, vehicle, [{"lat": 9.5, "lon": -13.7, "at": at}])
        track = _track(client, w.ops.headers, vehicle, now - timedelta(hours=1), now)
        assert (track["signal"], len(track["points"])) == (state, 1)
        # Une seule mesure : ni distance, ni arrêt, ni interruption déduits.
        assert (track["distance_km"], track["stops"], track["gaps"]) == (0.0, [], [])
    silent = _vehicle(client, w)
    assert _track(client, w.ops.headers, silent, now - timedelta(hours=1), now)["signal"] == "NONE"
    # Trace faite seulement de positions imprécises : tout est écarté, rien n'est calculé.
    vague = _vehicle(client, w)
    _insert(
        w.t,
        vague,
        [
            {
                "lat": 9.5 + m / 100,
                "lon": -13.7,
                "at": now - timedelta(minutes=30 - m),
                "acc": 101.0,
                "device": "traceur-imprecis",
            }
            for m in range(0, 25, 5)
        ],
    )
    track = _track(client, w.ops.headers, vague, now - timedelta(hours=1), now)
    assert (track["ignored_points"], track["distance_km"], track["stops"]) == (5, 0.0, [])


def test_gps_pagination_bounds(client: TestClient, w: World) -> None:  # noqa: F811
    vehicle = _vehicle(client, w)
    client.put(
        f"{API}/sites/{w.t.sites['S1']}/gps-policy", headers=w.ops.headers, json={"speed_limit_kmh": 30}
    )
    send = _tracker(client, w, vehicle)
    for n in range(1, 7):  # excès, retour sous la limite, trois fois
        assert send(5 * n, 10.0, -12.0, 60.0 if n % 2 else 10.0) == 204
    url = f"{API}/gps/alerts"
    seen: list[str] = []
    for page in (1, 2, 3, 4):
        body = client.get(url, headers=w.ops.headers, params={"page": page, "page_size": 1}).json()
        assert body["total"] == 3 and len(body["items"]) == (1 if page <= 3 else 0)
        seen += [a["gps_alert_id"] for a in body["items"]]
    assert len(set(seen)) == 3
    for bad in ({"page": 0}, {"page_size": 0}, {"page_size": 100_000}):
        assert client.get(url, headers=w.ops.headers, params=bad).status_code == 422, bad
    quarantine = f"{API}/vehicles/{vehicle}/gps/quarantine"
    for limit, status in ((0, 422), (1, 200), (200, 200), (201, 422)):
        got = client.get(quarantine, headers=w.ops.headers, params={"limit": limit})
        assert got.status_code == status, limit


def test_tracker_follows_vehicle_to_its_new_site(client: TestClient, w: World, api: Api) -> None:  # noqa: F811
    """Décision D3 (29-12) : le rattachement du traceur suit l'engin ; le même jeton continue d'émettre et ses
    positions arrivent sur le nouveau site. Déplacement journalisé sur l'ancien et le nouveau site."""
    vehicle = _vehicle(client, w)
    device, headers = _provision(client, w, vehicle)
    start = datetime.now(UTC) - timedelta(minutes=10)  # le trajet ne se lit pas au-delà de maintenant
    # Traceur posé avant les positions rejouées (une position antérieure à l'installation est refusée).
    with new_session() as db:
        set_tenant_context(db, w.t.tenant_id)
        db.execute(
            text("UPDATE fleet_gps_device_binding SET active_from = :at WHERE device_id = :d"),
            {"at": start - timedelta(minutes=1), "d": device},
        )
        db.commit()

    def send(sequence: int) -> int:
        body = {
            "device_id": device,
            "sequence": sequence,
            "latitude": 9.7,
            "longitude": -13.2,
            "accuracy_m": 8.0,
            "recorded_at": (start + timedelta(seconds=5 * sequence)).isoformat(),
        }
        return client.post(f"{API}/gps/telemetry", headers=headers, json=body).status_code

    assert send(1) == 204
    current = client.get(f"{API}/vehicles/{vehicle}", headers=w.t.admin.headers)
    moved = client.patch(
        f"{API}/vehicles/{vehicle}",
        headers={**w.t.admin.headers, "If-Match": current.headers["ETag"]},
        json={"site_id": str(w.t.sites["S2"])},
    )
    assert moved.status_code == 200, moved.text
    assert send(2) == 204  # avant D3 : 401, engin invisible sans alerte
    ops_s2 = api.user(w.t, "OPS_MANAGER", "SITE", "S2")
    track = _track(client, ops_s2.headers, vehicle, start, start + timedelta(minutes=5))
    assert _instants(track) == [start + timedelta(seconds=10)]
    tracker = client.get(f"{API}/vehicles/{vehicle}/gps/tracker", headers=w.ops.headers)
    assert tracker.status_code == 200 and tracker.json()["device_id"] == device
    events = client.get(
        f"{API}/audit-events", headers=w.t.admin.headers, params={"action": "gps.tracker.site_move"}
    ).json()["items"]
    assert sorted(e["site_id"] for e in events) == sorted([str(w.t.sites["S1"]), str(w.t.sites["S2"])])
    assert all(e["after_data"] == {"site_id": str(w.t.sites["S2"])} for e in events)
