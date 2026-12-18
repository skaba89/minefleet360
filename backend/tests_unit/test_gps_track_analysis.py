"""P9-15 : qualité des points, arrêts atypiques et temps par zone (fonctions pures de gps_history).

Aucune position n'est inventée : chaque résultat se déduit des seuls points mesurés et retenus.
"""

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.fleet.gps_history import (
    TrackOut,
    ZoneTime,
    classified_stops,
    classify,
    gaps,
    stop_reasons,
    stops,
    usable,
    zone_times,
)

T0 = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
LOADING = uuid.UUID(int=1)
RESTRICTED = uuid.UUID(int=2)
BOUNDARY = uuid.UUID(int=3)


@dataclass
class P:
    latitude: float
    longitude: float
    recorded_at: datetime
    accuracy_m: float | None = 10.0
    gps_position_id: uuid.UUID = field(default_factory=uuid.uuid4)


def at(minutes: float, lat: float = 9.5, lon: float = -13.7, acc: float | None = 10.0) -> P:
    return P(lat, lon, T0 + timedelta(minutes=minutes), acc)


def fence(kind: str, name: str = "Zone") -> SimpleNamespace:
    return SimpleNamespace(kind=kind, name=name)


# --- Qualité des points ----------------------------------------------------------------------------


def test_classify_marks_each_discarded_point_with_its_reason() -> None:
    points = [
        at(0),
        at(1, acc=500.0),  # imprécis
        at(1),  # première mesure retenue à 1 min
        at(1, lat=9.5001),  # même horodatage qu'un point retenu : doublon (autre équipement)
        at(0.5),  # horodatage antérieur au dernier point retenu : hors ordre
        at(2, lat=9.9),  # ~44 km en 1 min : saut incohérent
        at(3, lat=9.5005),
        at(4, acc=None),  # précision non transmise : retenue (rien ne prouve qu'elle soit fausse)
    ]
    assert classify(points) == [
        "OK",
        "IMPRECISE",
        "OK",
        "DUPLICATE_TIME",
        "OUT_OF_ORDER",
        "IMPLAUSIBLE_JUMP",
        "OK",
        "OK",
    ]
    assert usable(points) == [points[0], points[2], points[6], points[7]]


def test_classify_never_moves_or_rewrites_a_point() -> None:
    points = [at(0), at(1, lat=9.9), at(2)]
    before = [(p.latitude, p.longitude, p.recorded_at) for p in points]
    classify(points)
    usable(points)
    assert [(p.latitude, p.longitude, p.recorded_at) for p in points] == before


def test_gap_is_reported_not_filled() -> None:
    kept = usable([at(0), at(5), at(47), at(48)])
    assert len(kept) == 4  # aucun point ajouté dans le trou
    assert [(g.start, g.minutes) for g in gaps(kept)] == [(T0 + timedelta(minutes=5), 42)]


# --- Arrêts atypiques ------------------------------------------------------------------------------


def test_stop_reasons_are_deterministic() -> None:
    assert stop_reasons(20, {"LOADING_AREA"}, True) == []
    assert stop_reasons(20, set(), True) == ["OUTSIDE_OPERATIONAL_ZONES"]
    assert stop_reasons(20, {"SITE_BOUNDARY"}, True) == ["OUTSIDE_OPERATIONAL_ZONES"]
    # Sans zone d'exploitation configurée, « hors zone » n'est pas jugeable : aucun motif inventé.
    assert stop_reasons(20, set(), False) == []
    assert stop_reasons(20, {"RESTRICTED", "SITE_BOUNDARY"}, True) == [
        "OUTSIDE_OPERATIONAL_ZONES",
        "RESTRICTED_ZONE",
    ]
    assert stop_reasons(60, {"WORKSHOP"}, True) == ["LONG_STOP"]
    assert stop_reasons(59.9, {"WORKSHOP"}, True) == []


def test_classified_stops_use_the_anchor_zone_and_duration() -> None:
    # Arrêt de 20 min dans la zone de chargement, puis arrêt de 70 min hors de toute zone d'exploitation.
    loading = [at(m) for m in range(0, 21, 2)]
    travel = [at(22, lat=9.503), at(24, lat=9.507)]
    roadside = [at(m, lat=9.51) for m in range(26, 97, 5)]
    points = loading + travel + roadside
    inside = {p.gps_position_id: {LOADING, BOUNDARY} for p in loading}
    inside |= {p.gps_position_id: {BOUNDARY} for p in travel + roadside}
    kinds = {LOADING: "LOADING_AREA", BOUNDARY: "SITE_BOUNDARY", RESTRICTED: "RESTRICTED"}
    found, runs = classified_stops(points, inside, kinds)
    assert [(s.minutes, s.atypical, s.atypical_reasons) for s in found] == [
        (20, False, []),
        (70, True, ["OUTSIDE_OPERATIONAL_ZONES", "LONG_STOP"]),
    ]
    assert set(found[0].geofence_ids) == {LOADING, BOUNDARY}
    # Les positions d'arrêt sont celles des mesures d'ancrage, jamais une moyenne ou un centre estimé.
    assert (found[1].latitude, found[1].longitude) == (roadside[0].latitude, roadside[0].longitude)
    assert [(s.start, s.end, s.minutes) for s in stops(points)] == [
        (s.start, s.end, s.minutes) for s in found
    ]
    assert runs == [(0, 10), (13, 27)]


def test_restricted_zone_stop_is_atypical_even_when_short() -> None:
    points = [at(m) for m in range(0, 17, 4)]
    inside = {p.gps_position_id: {RESTRICTED} for p in points}
    found, _ = classified_stops(points, inside, {RESTRICTED: "RESTRICTED", LOADING: "LOADING_AREA"})
    assert found[0].atypical_reasons == ["OUTSIDE_OPERATIONAL_ZONES", "RESTRICTED_ZONE"]


def test_signal_gap_breaks_a_stop_instead_of_extending_it() -> None:
    # 10 min mesurées, trou de 40 min au même endroit, 10 min mesurées : aucun arrêt de 60 min inventé.
    points = [at(m) for m in (0, 5, 10, 50, 55, 60)]
    found, _ = classified_stops(points, {}, {})
    assert found == []


# --- Temps par zone --------------------------------------------------------------------------------


def test_zone_times_measure_only_consecutive_measurements() -> None:
    fences = {LOADING: fence("LOADING_AREA", "Chargement")}
    first = [at(m) for m in range(0, 21, 2)]  # 20 min mesurées, arrêt de 20 min
    out = [at(22, lat=9.52), at(24, lat=9.53)]
    second = [at(30), at(32), at(72), at(74)]  # 2 min + trou de 40 min + 2 min
    points = first + out + second
    inside = {p.gps_position_id: {LOADING} for p in first + second}
    _, runs = classified_stops(points, inside, {LOADING: "LOADING_AREA"})
    [zone] = zone_times(points, inside, fences, runs)
    assert zone == ZoneTime(
        site_geofence_id=LOADING,
        geofence_name="Chargement",
        geofence_kind="LOADING_AREA",
        visits=2,
        measured_minutes=24.0,
        unmeasured_minutes=40.0,
        stopped_minutes=20.0,
        inside_at_window_start=True,
        inside_at_window_end=True,
    )


def test_zone_times_ignore_zones_never_measured_and_empty_tracks() -> None:
    fences = {LOADING: fence("LOADING_AREA"), RESTRICTED: fence("RESTRICTED")}
    points = [at(0), at(2)]
    assert zone_times([], {}, fences, []) == []
    assert zone_times(points, {}, fences, []) == []
    # Un passage dans la zone entre deux mesures hors zone n'est pas vu : rien n'est supposé.
    inside = {points[1].gps_position_id: {RESTRICTED}}
    [zone] = zone_times(points, inside, fences, [])
    assert (zone.visits, zone.measured_minutes, zone.inside_at_window_start) == (1, 0.0, False)


def test_track_contract_exposes_no_arrival_estimate() -> None:
    """Règle de smart_eta : aucun temps d'arrivée dérivé d'une distance (à vol d'oiseau ou mesurée)."""
    names = set(TrackOut.model_fields) | set(ZoneTime.model_fields)
    assert not {n for n in names if "eta" in n.split("_") or "arrival" in n or "duration" in n}
