"""Décision D1 (29-12, règle gps-norm-2) : premier point GPS confirmé par le suivant. Calcul pur."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.fleet.gps_history import classify, distance_km

T0 = datetime(2026, 12, 29, 8, tzinfo=UTC)


def _p(seconds: int, lat: float, accuracy: float = 5.0) -> SimpleNamespace:
    return SimpleNamespace(
        recorded_at=T0 + timedelta(seconds=seconds), latitude=lat, longitude=-12.0, accuracy_m=accuracy
    )


def test_wrong_first_point_is_discarded_when_two_consistent_points_follow() -> None:
    points = [_p(0, 10.07), _p(30, 10.0), _p(60, 10.0005), _p(90, 10.001)]
    assert classify(points) == ["IMPLAUSIBLE_JUMP", "OK", "OK", "OK"]
    # La distance ne compte plus le faux trajet de 7,8 km.
    kept = [p for p, q in zip(points, classify(points), strict=True) if q == "OK"]
    assert distance_km(kept) < 0.2


def test_isolated_jump_after_a_true_first_point_is_still_discarded() -> None:
    assert classify([_p(0, 10.0), _p(30, 10.07), _p(60, 10.0005)]) == ["OK", "IMPLAUSIBLE_JUMP", "OK"]


def test_without_a_following_point_the_first_point_is_kept() -> None:
    assert classify([_p(0, 10.0), _p(30, 10.07)]) == ["OK", "IMPLAUSIBLE_JUMP"]


def test_confirmed_first_point_or_anchor_is_never_replaced() -> None:
    confirmed = [_p(0, 10.0), _p(30, 10.0005), _p(60, 10.07), _p(90, 10.0705)]
    assert classify(confirmed) == ["OK", "OK", "IMPLAUSIBLE_JUMP", "IMPLAUSIBLE_JUMP"]
    anchored = [_p(0, 10.07), _p(30, 10.0), _p(60, 10.0005)]
    assert classify(anchored, first_confirmed=True) == ["OK", "IMPLAUSIBLE_JUMP", "IMPLAUSIBLE_JUMP"]


def test_imprecise_points_are_ignored_for_the_confirmation() -> None:
    points = [_p(0, 10.07), _p(30, 10.0), _p(45, 10.3, accuracy=5000.0), _p(60, 10.0005)]
    assert classify(points) == ["IMPLAUSIBLE_JUMP", "OK", "IMPRECISE", "OK"]
