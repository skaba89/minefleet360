"""Contrat « recalcul des états après position tardive » (§1.3) : preuve du comportement.

L'écart de la matrice de reprise (« recalcul des états/géofences après tardif ») est
clos par la politique du moteur d'alertes ; ce fichier la matérialise par des essais
réels via la vraie API traceur (règle mission §5 : jamais de déclaration sans essai) :

1. **La mesure la plus récente fait foi** : un point stocké plus ancien que la
   dernière mesure n'ouvre ni ne ferme aucune alerte (a priori du moteur : il
   s'arrête avant l'évaluation). L'historique reste complet et chronologique.
2. **Les transitions suivent le temps mesuré, pas l'arrivée** : les points du
   silence, reçus en lot lors d'une resynchronisation, évaluent les zones contre
   la précédente position *chronologique* ; `opened_at`/`closed_at` portent le
   `recorded_at` du traceur, jamais l'instant de réception.
3. **Le cycle SIGNAL_LOST est fermé par le temps mesuré** : l'alerte ouverte par
   le balayage (gps_signal_sweep) se ferme à l'ingestion d'une position tardive
   au `max(opened_at, recorded_at)` — la reprise du traceur date la reprise
   réelle, pas l'arrivée du lot.

Le hors-ordre de séquence est déjà refusé (test_gps_simulateur_degrades) : le
seul cas de tardif observable est le silence puis la reprise en ordre.
"""

import uuid as uuid_module
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.db import new_session
from app.core.tenancy import set_tenant_context
from app.fleet.gps_signal_sweep import sweep_tenant_signal_loss
from tests.conftest import API
from tests.test_assignment import World, _vehicle, w  # noqa: F401
from tests.test_gps_alerts import _alerts, _installed_since, _tracker

ZONES = {
    "LIMITE": ("SITE_BOUNDARY", [(-12.10, 9.90), (-11.90, 9.90), (-11.90, 10.10), (-12.10, 10.10)]),
    "INTERDIT": ("RESTRICTED", [(-12.02, 9.98), (-11.98, 9.98), (-11.98, 10.02), (-12.02, 10.02)]),
}


def _creer_zones(client: TestClient, world: World, site: str) -> None:
    for code, (kind, ring) in ZONES.items():
        made = client.post(
            f"{API}/geofences",
            headers=world.ops.headers,
            json={"site_id": site, "code": code, "name": f"Zone {code}", "kind": kind, "coordinates": ring},
        )
        assert made.status_code == 201, made.text


def _signal_lost(tenant_id) -> dict | None:  # type: ignore[type-arg]
    db = new_session()
    try:
        set_tenant_context(db, tenant_id)
        row = db.execute(
            text(
                "SELECT opened_at, last_measured_at, closed_at FROM gps_alert"
                " WHERE kind = 'SIGNAL_LOST' ORDER BY opened_at DESC LIMIT 1"
            )
        ).first()
        return dict(row._mapping) if row is not None else None
    finally:
        db.close()


def test_point_tardif_plus_ancien_ne_touche_aucun_etat(client: TestClient, w: World) -> None:  # noqa: F811
    """Politique 1 : la mesure la plus récente fait foi. Un point stocké en
    retard (t12 après t15) n'ouvre pas l'entrée en zone interdite qu'il aurait
    déclenchée à sa date ; l'historique reste complet."""
    vehicle = _vehicle(client, w)
    site = str(w.t.sites["S1"])
    _creer_zones(client, w, site)
    # Déplacements réalistes (D2 : un saut impossible n'ouvre aucune alerte de zone) : 7,8 km en 10 min.
    send = _tracker(client, w, vehicle, start=datetime.now(UTC) - timedelta(hours=2))
    assert send(0, 10.05, -12.05, 15.0) == 204  # état initial hors zones
    assert send(600, 10.00, -12.00, 15.0) == 204  # entrée en zone interdite
    assert send(1200, 10.05, -12.05, 15.0) == 204  # sortie : ENTRY historique fermé
    assert send(900, 10.00, -12.00, 15.0) == 204  # retard : re-place dans la zone entre les deux
    alerts = _alerts(client, w.ops.headers)
    assert [a["kind"] for a in alerts] == ["RESTRICTED_ZONE_ENTRY"]
    assert alerts[0]["closed_at"] == alerts[0]["opened_at"]  # aucun état nouveau ni rouvert
    db = new_session()
    try:
        set_tenant_context(db, w.t.tenant_id)
        # Les trois mesures sont conservées, dans l'ordre chronologique mesuré.
        mesurees = [
            r.recorded_at
            for r in db.execute(text("SELECT recorded_at FROM fleet_gps_position ORDER BY recorded_at")).all()
        ]
        assert len(mesurees) == 4 and mesurees == sorted(mesurees)
    finally:
        db.close()


def test_resynchronisation_transitions_au_temps_mesure(client: TestClient, w: World) -> None:  # noqa: F811
    """Politique 2 : le lot du silence évalue les zones contre la précédente
    chronologique ; opened_at/closed_at portent le recorded_at du traceur."""
    vehicle = _vehicle(client, w)
    site = str(w.t.sites["S1"])
    _creer_zones(client, w, site)
    device = "fictif-" + uuid_module.uuid4().hex
    token = client.post(
        f"{API}/vehicles/{vehicle}/gps/tracker", headers=w.ops.headers, json={"device_id": device}
    ).json()["token"]
    # Déplacements réalistes (D2 : un saut impossible n'ouvre aucune alerte de zone).
    start = datetime.now(UTC) - timedelta(hours=2)
    _installed_since(w.t.tenant_id, device, start - timedelta(minutes=1))

    def envoi(seq: int, seconds: int, lat: float, lon: float) -> int:
        return client.post(
            f"{API}/gps/telemetry",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "device_id": device,
                "sequence": seq,
                "latitude": lat,
                "longitude": lon,
                "recorded_at": (start + timedelta(seconds=seconds)).isoformat(),
            },
        ).status_code

    assert envoi(1, 5, 10.05, -12.05) == 204  # dernier point avant le silence : hors zones
    # Silence du traceur, puis reprise : le lot du silence, dans l'ordre mesuré.
    assert envoi(2, 600, 10.00, -12.00) == 204  # entrée en zone interdite (tardif)
    assert envoi(3, 3000, 10.30, -12.30) == 204  # sortie zone + sortie du site (tardif)
    alerts = _alerts(client, w.ops.headers)
    assert [(a["kind"], a["geofence_name"]) for a in alerts] == [
        ("SITE_BOUNDARY_EXIT", "Zone LIMITE"),
        ("RESTRICTED_ZONE_ENTRY", "Zone INTERDIT"),
    ]
    entree, sortie = alerts[1], alerts[0]
    assert entree["opened_at"] == entree["closed_at"]  # ouverte et fermée au temps mesuré
    opened = [datetime.fromisoformat(a["opened_at"].replace("Z", "+00:00")) for a in (entree, sortie)]
    assert opened == [start + timedelta(seconds=600), start + timedelta(seconds=3000)]


def test_signal_lost_ferme_a_la_reprise_mesuree(client: TestClient, w: World) -> None:  # noqa: F811
    """Politique 3 : SIGNAL_LOST ouvert par le balayage, fermé par le premier
    point tardif de la reprise au temps mesuré, pas à l'arrivée du lot."""
    vehicle = _vehicle(client, w)
    site = str(w.t.sites["S1"])
    policy = client.put(
        f"{API}/sites/{site}/gps-policy", headers=w.ops.headers, json={"signal_loss_minutes": 5}
    )
    assert policy.status_code == 200 and policy.json()["signal_loss_minutes"] == 5
    device = "fictif-" + uuid_module.uuid4().hex
    token = client.post(
        f"{API}/vehicles/{vehicle}/gps/tracker", headers=w.ops.headers, json={"device_id": device}
    ).json()["token"]
    start = datetime.now(UTC)

    def envoi(seq: int, seconds: int, lat: float, lon: float) -> int:
        return client.post(
            f"{API}/gps/telemetry",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "device_id": device,
                "sequence": seq,
                "latitude": lat,
                "longitude": lon,
                "recorded_at": (start + timedelta(seconds=seconds)).isoformat(),
            },
        ).status_code

    assert envoi(1, 2, 10.05, -12.05) == 204
    assert _signal_lost(w.t.tenant_id) is None  # le balayage avant le délai : rien
    # Balayage 6 minutes plus tard : la dernière mesure date de plus que le délai.
    db = new_session()
    try:
        set_tenant_context(db, w.t.tenant_id)
        ouverts = sweep_tenant_signal_loss(db, w.t.tenant_id, start + timedelta(minutes=6))
        db.commit()
    finally:
        db.close()
    assert ouverts == 1
    ouverte = _signal_lost(w.t.tenant_id)
    assert ouverte is not None and ouverte["closed_at"] is None
    assert ouverte["last_measured_at"] == start + timedelta(seconds=2)

    # Reprise : le lot du silence (dans l'ordre mesuré) ferme la perte de signal.
    assert envoi(2, 50, 10.05, -12.05) == 204
    assert envoi(3, 95, 10.06, -12.06) == 204
    fermee = _signal_lost(w.t.tenant_id)
    assert fermee is not None
    # La fermeture est déclenchée par la reprise ; elle ne peut pas précéder la
    # détection (max(opened_at, recorded_at)) : ici le point tardif de la reprise
    # est antérieur à l'ouverture du balayage, la fermeture porte donc l'ouverture.
    assert fermee["closed_at"] == start + timedelta(minutes=6)
    assert all(a["closed_at"] is not None for a in _alerts(client, w.ops.headers, kind="SIGNAL_LOST"))
