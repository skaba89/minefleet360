"""P12-14 : seuils explicites (valeurs de travail) de l'analyse de trajet, bords temporels et distance.

Fixtures synthétiques uniquement (coordonnées fictives) : aucune donnée GPS réelle.
"""

import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.fleet import gps_history
from app.fleet.gps_history import (
    WORKING_THRESHOLDS,
    TrackOut,
    TrackThresholds,
    classify,
    distance_km,
    gaps,
    haversine_m,
    stop_reasons,
    stop_runs,
    stops,
    zone_times,
)

# 23:50 UTC : la fenêtre traverse minuit UTC (et minuit local pour un site à UTC+0, Africa/Conakry).
T0 = datetime(2026, 12, 1, 23, 50, tzinfo=UTC)
LOADING = uuid.UUID(int=1)


@dataclass
class P:
    latitude: float
    longitude: float
    recorded_at: datetime
    accuracy_m: float | None = 10.0
    gps_position_id: uuid.UUID = field(default_factory=uuid.uuid4)


def at(minutes: float, lat: float = 9.5, lon: float = -13.7, acc: float | None = 10.0) -> P:
    return P(lat, lon, T0 + timedelta(minutes=minutes), acc)


def test_working_thresholds_are_explicit_and_keep_historic_values() -> None:
    assert WORKING_THRESHOLDS == TrackThresholds(
        gap=timedelta(minutes=10),
        stop_radius_m=50.0,
        stop_min=timedelta(minutes=15),
        atypical_stop_min=timedelta(minutes=60),
        max_accuracy_m=100.0,
        max_speed_kmh=150.0,
    )
    # Alias historiques importés ailleurs (ingestion, dispatch) : mêmes valeurs, aucun second jeu caché.
    assert gps_history.GAP == WORKING_THRESHOLDS.gap
    assert gps_history.STOP_MIN == WORKING_THRESHOLDS.stop_min
    assert gps_history.STOP_RADIUS_M == WORKING_THRESHOLDS.stop_radius_m
    with pytest.raises(AttributeError):
        WORKING_THRESHOLDS.stop_min = timedelta(minutes=1)  # type: ignore[misc]


def test_stop_duration_threshold_is_a_parameter_not_a_hidden_constant() -> None:
    points = [at(m) for m in range(0, 11, 2)]  # 10 min immobile
    assert stops(points) == []  # valeur de travail : 15 min
    shorter = replace(WORKING_THRESHOLDS, stop_min=timedelta(minutes=10))
    [stop] = stops(points, shorter)
    assert (stop.start, stop.end, stop.minutes) == (T0, T0 + timedelta(minutes=10), 10)


def test_stop_radius_threshold_is_a_parameter() -> None:
    # ~67 m vers le nord à 4 min, puis immobile : hors du rayon de 50 m de l'ancre.
    points = [at(0), at(2), at(4, lat=9.5006), at(10, lat=9.5006), at(20, lat=9.5006)]
    assert haversine_m(9.5, -13.7, 9.5006, -13.7) > 50
    assert [(s.start, s.minutes) for s in stops(points)] == [(T0 + timedelta(minutes=4), 16)]
    wide = replace(WORKING_THRESHOLDS, stop_radius_m=100.0)
    assert [(s.start, s.minutes) for s in stops(points, wide)] == [(T0, 20)]


def test_stop_crossing_midnight_is_one_stop_with_exact_utc_duration() -> None:
    points = [at(m) for m in range(0, 31, 5)]  # 23:50 → 00:20 UTC
    [stop] = stops(points)
    assert stop.start.date() != stop.end.date()
    assert stop.minutes == 30


def test_signal_gap_cuts_the_stop_and_is_never_counted_as_stopped() -> None:
    # Immobile 0–16 min, trou de 30 min, de nouveau au même endroit 46–50 min.
    points = [at(m) for m in (0, 4, 8, 12, 16)] + [at(m) for m in (46, 48, 50)]
    assert stop_runs(points) == [(0, 4)]
    assert [(g.start, g.minutes) for g in gaps(points)] == [(T0 + timedelta(minutes=16), 30)]
    # Le même trou devient « mesuré » seulement si l'on change explicitement le seuil de trou.
    tolerant = replace(WORKING_THRESHOLDS, gap=timedelta(minutes=40))
    assert stop_runs(points, tolerant) == [(0, 7)]
    assert gaps(points, tolerant) == []


def test_rejected_points_never_feed_stops_or_distance() -> None:
    # Le point imprécis (500 m) serait un déplacement de ~1,1 km : écarté, il ne crée ni distance ni coupure.
    raw = [at(0), at(5), at(8, lat=9.51, acc=500.0), at(10), at(15), at(20)]
    qualities = classify(raw)
    assert qualities[2] == "IMPRECISE"
    kept = [p for p, q in zip(raw, qualities, strict=True) if q == "OK"]
    assert distance_km(kept) == 0.0
    assert [s.minutes for s in stops(kept)] == [20]
    # Avec une précision tolérée plus large (paramètre explicite), le même point est retenu et coupe l'arrêt.
    loose = replace(WORKING_THRESHOLDS, max_accuracy_m=1000.0)
    assert classify(raw, loose)[2] == "OK"


def test_distance_is_gps_geodesic_sum_excluding_gaps_never_a_road_distance() -> None:
    a = at(0)
    b = at(5, lat=9.51)  # ~1,11 km plein nord en 5 min
    c = at(30, lat=9.52)  # après un trou de 25 min : segment non compté
    expected = round(haversine_m(9.5, -13.7, 9.51, -13.7) / 1000, 3)
    assert distance_km([a, b, c]) == expected
    # Contrat du trajet : une seule distance, aucun champ de distance routière ni d'estimation d'arrivée.
    fields = set(TrackOut.model_fields)
    assert "distance_km" in fields
    assert not {f for f in fields if "road" in f or "route" in f or "eta" in f.split("_") or "arrival" in f}


def test_long_stop_threshold_is_a_parameter() -> None:
    assert stop_reasons(45, {"LOADING_AREA"}, True) == []
    short = replace(WORKING_THRESHOLDS, atypical_stop_min=timedelta(minutes=30))
    assert stop_reasons(45, {"LOADING_AREA"}, True, short) == ["LONG_STOP"]


def test_zone_time_gap_threshold_is_a_parameter() -> None:
    points = [at(0), at(5), at(25)]
    inside = {p.gps_position_id: {LOADING} for p in points}
    fences = {LOADING: SimpleNamespace(kind="LOADING_AREA", name="Fosse fictive")}
    [z] = zone_times(points, inside, fences, [])
    assert (z.measured_minutes, z.unmeasured_minutes) == (5.0, 20.0)
    tolerant = replace(WORKING_THRESHOLDS, gap=timedelta(minutes=30))
    [z2] = zone_times(points, inside, fences, [], tolerant)
    assert (z2.measured_minutes, z2.unmeasured_minutes) == (25.0, 0.0)
