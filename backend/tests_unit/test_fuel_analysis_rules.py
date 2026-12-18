"""P9-13 : règles déterministes des analyses carburant (sans base, valeurs fictives)."""

from datetime import date, timedelta
from decimal import Decimal as D

from app.fuel.analysis import MIN_HISTORY_DAYS, forecast, replenishment, robust_check

REGULAR = [D("10"), D("10.2"), D("9.8"), D("10.1"), D("9.9"), D("10"), D("10.05")]
TODAY = date(2026, 12, 18)


def test_robust_check_refuses_to_conclude_below_the_minimum() -> None:
    check = robust_check(D("40"), REGULAR[:5], 6)
    assert check["status"] == "INSUFFICIENT_DATA"
    assert (check["sample_size"], check["minimum_sample_size"]) == (5, 6)
    assert check["median"] is None and check["score"] is None


def test_robust_check_flags_both_directions_and_keeps_ordinary_values() -> None:
    assert robust_check(D("25"), REGULAR, 6)["status"] == "DEVIATION_HIGH"
    assert robust_check(D("4"), REGULAR, 6)["status"] == "DEVIATION_LOW"
    usual = robust_check(D("10.3"), REGULAR, 6)
    assert usual["status"] == "WITHIN_RANGE"
    assert (usual["median"], usual["sample_size"]) == (D("10.000"), 7)


def test_robust_check_floor_avoids_flagging_tiny_moves_on_a_flat_history() -> None:
    flat = [D("10")] * 8  # MAD nul : dispersion plancher = 5 % de la médiane = 0,5
    assert robust_check(D("11"), flat, 6)["score"] == D("2.00")
    assert robust_check(D("11"), flat, 6)["status"] == "WITHIN_RANGE"
    assert robust_check(D("12"), flat, 6)["status"] == "DEVIATION_HIGH"


def test_robust_check_on_an_all_zero_history() -> None:
    zero = [D("0")] * 6
    assert robust_check(D("0"), zero, 6)["status"] == "WITHIN_RANGE"
    restart = robust_check(D("700"), zero, 6)
    assert (restart["status"], restart["score"]) == ("DEVIATION_HIGH", None)


def _series(days: int, liters: str = "100") -> dict[date, D]:
    return {TODAY - timedelta(days=offset): D(liters) for offset in range(1, days + 1)}


def test_forecast_needs_two_temporal_tests() -> None:
    assert forecast({}, None, TODAY)["status"] == "INSUFFICIENT_DATA"
    short = forecast(_series(41), TODAY - timedelta(days=MIN_HISTORY_DAYS - 1), TODAY)
    assert (short["status"], len(short["folds"]), short["daily_mean_liters"]) == (
        "INSUFFICIENT_DATA",
        1,
        None,
    )
    enough = forecast(_series(42), TODAY - timedelta(days=MIN_HISTORY_DAYS), TODAY)
    assert (enough["status"], len(enough["folds"])) == ("AVAILABLE", 2)
    assert (enough["daily_mean_liters"], enough["error_share"], enough["high_error"]) == (
        D("100.000"),
        D(0),
        False,
    )


def test_forecast_tests_never_see_their_own_week() -> None:
    """Pic de la dernière semaine : la prévision de cette semaine l'ignore, l'erreur le montre."""
    series = _series(70)
    for offset in range(1, 8):
        series[TODAY - timedelta(days=offset)] = D("300")
    result = forecast(series, TODAY - timedelta(days=70), TODAY)
    last = result["folds"][-1]
    assert (last["test_start"], last["test_end"]) == (TODAY - timedelta(days=7), TODAY - timedelta(days=1))
    assert (last["predicted_liters"], last["actual_liters"]) == (D("700.000"), D("2100.000"))
    # Erreur = 1400 / (3 × 700 + 2100) = 0,33 ; bande ±33 % autour de la moyenne des 28 derniers jours.
    assert result["error_share"] == D("0.33")
    assert result["daily_mean_liters"] == D("150.000")
    assert (result["daily_low_liters"], result["daily_high_liters"]) == (D("100.500"), D("199.500"))


def test_forecast_without_recent_consumption_gives_no_figure() -> None:
    series = {TODAY - timedelta(days=offset): D("100") for offset in range(40, 70)}
    result = forecast(series, TODAY - timedelta(days=70), TODAY)
    assert result["status"] == "NO_RECENT_CONSUMPTION" and result["daily_mean_liters"] is None


def _replenish(available: str, *, incoming: str | None = "0", status: str = "AVAILABLE") -> dict:  # type: ignore[type-arg]
    return replenishment(
        status=status,
        available=D(available),
        capacity=D("5000"),
        safety=D("200"),
        incoming=None if incoming is None else D(incoming),
        mean=D("100"),
        high=D("120"),
        lead_time_days=3,
    )


def test_replenishment_is_an_explainable_suggestion() -> None:
    calm = _replenish("1000")
    # Point de commande = 200 (sécurité) + 120 × 3 (consommation haute pendant le délai) = 560.
    assert (calm["status"], calm["reorder_point_liters"], calm["days_until_reorder_point"]) == (
        "NOT_NEEDED",
        D("560.000"),
        D("4.4"),
    )
    low = _replenish("500")
    # À la livraison : 500 − 100 × 3 = 200 L restants ; remplir la cuve de 5000 L demande 4800 L.
    assert (low["status"], low["suggested_liters"]) == ("REORDER_SUGGESTED", D("4800"))
    # Une commande approuvée non livrée compte dans la position de stock.
    assert _replenish("500", incoming="1000")["status"] == "NOT_NEEDED"
    hidden = _replenish("500", incoming=None)
    assert (hidden["incoming_liters"], hidden["stock_position_liters"]) == (None, D("500.000"))
    empty = _replenish("-50")
    assert empty["suggested_liters"] == D("5000")  # jamais plus que la capacité


def test_no_suggestion_without_a_usable_forecast() -> None:
    result = _replenish("10", status="INSUFFICIENT_DATA")
    assert result["status"] == "NOT_COMPUTED" and result["suggested_liters"] is None
