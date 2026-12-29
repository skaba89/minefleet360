"""Disponibilité des données prédictives (P12-16) : règle pure, sans base. Aucun modèle n'est évalué ici."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.maintenance.predictive_readiness import (
    PREREQUISITES,
    STATUS_DATA_ABSENT,
    STATUS_NO_MODEL,
    WORKING_VALUE,
    Failure,
    ReadinessFacts,
    ReadinessParameters,
    VehicleMeters,
    assess,
    median_gap_days,
)

CUTOFF = datetime(2026, 12, 1, tzinfo=UTC)


def _criteria(result):  # type: ignore[no-untyped-def]
    return {c.code: c for c in result.criteria}


def _rich_facts(provenance_known: bool) -> ReadinessFacts:
    """Jeu fictif remplissant chaque critère de données (2 ans, 12 engins, relevés hebdomadaires)."""
    vehicles = [uuid.UUID(int=i + 1) for i in range(12)]
    start = CUTOFF - timedelta(days=730)
    failures = tuple(
        Failure(vehicles[i % 12], "ENGINE", start + timedelta(days=12 * i + 1), labelled=True)
        for i in range(60)
    )
    meters = tuple(
        VehicleMeters(v, True, tuple(start + timedelta(days=7 * k) for k in range(105))) for v in vehicles
    )
    return ReadinessFacts(CUTOFF, failures, meters, provenance_known=provenance_known)


def test_empty_scope_reports_missing_data_and_never_qualifies() -> None:
    result = assess(ReadinessFacts(CUTOFF))
    assert result.status == STATUS_DATA_ABSENT
    assert result.status_label == "prédictif NON QUALIFIÉ — données représentatives absentes"
    assert result.model_available is False
    assert result.history_start is None and result.history_days is None and result.split_at is None
    criteria = _criteria(result)
    for code in ("HISTORY_DEPTH", "LABELS_PER_SYMPTOM", "TEMPORAL_SPLIT", "METER_REGULARITY", "PROVENANCE"):
        assert criteria[code].missing_data and not criteria[code].met, code
    assert criteria["METER_REGULARITY"].value is None  # jamais 0 % inventé sans engin


def test_all_data_criteria_met_still_not_qualified_without_model() -> None:
    result = assess(_rich_facts(provenance_known=True))
    assert all(c.met for c in result.criteria)
    assert result.status == STATUS_NO_MODEL
    assert "NON QUALIFIÉ" in result.status_label
    assert result.model_available is False
    assert {p["code"] for p in result.prerequisites} == {code for code, _ in PREREQUISITES}
    assert all(p["status"] == "ABSENT" for p in result.prerequisites)


def test_unknown_provenance_blocks_even_rich_data() -> None:
    result = assess(_rich_facts(provenance_known=False))
    criteria = _criteria(result)
    assert not criteria["PROVENANCE"].met
    assert all(c.met for code, c in criteria.items() if code != "PROVENANCE")
    assert result.status == STATUS_DATA_ABSENT


def test_thresholds_are_exposed_as_unqualified_working_values() -> None:
    result = assess(ReadinessFacts(CUTOFF))
    assert result.parameters["qualification"] == WORKING_VALUE
    assert result.parameters["min_history_days"] == 365
    assert result.parameters["split_share"] == Decimal("0.7")


def test_labels_require_closure_with_diagnosis_and_count_per_symptom() -> None:
    v1, v2 = uuid.uuid4(), uuid.uuid4()
    at = CUTOFF - timedelta(days=30)
    facts = ReadinessFacts(
        CUTOFF,
        (
            Failure(v1, "BRAKES", at, labelled=True),
            Failure(v2, "BRAKES", at, labelled=False),
            Failure(v1, "ENGINE", at, labelled=False),
        ),
        (VehicleMeters(v1, True), VehicleMeters(v2, True)),
    )
    result = assess(facts)
    assert result.reported_failures == 3 and result.labelled_failures == 1
    first = result.by_symptom[0]
    assert (first.symptom_code, first.reported, first.labelled, first.vehicles_with_labels) == (
        "BRAKES",
        2,
        1,
        1,
    )
    assert _criteria(result)["LABELS_PER_SYMPTOM"].value == 1
    assert result.vehicles_with_labels == 1


def test_data_after_cutoff_is_ignored() -> None:
    v = uuid.uuid4()
    facts = ReadinessFacts(
        CUTOFF,
        (Failure(v, "ENGINE", CUTOFF, labelled=True), Failure(v, "ENGINE", CUTOFF + timedelta(days=1), True)),
        (VehicleMeters(v, True, (CUTOFF, CUTOFF + timedelta(days=2))),),
    )
    result = assess(facts)
    assert result.reported_failures == 0 and result.history_start is None


def test_history_depth_boundary_is_inclusive() -> None:
    v = uuid.uuid4()
    for days, met in ((365, True), (364, False)):
        facts = ReadinessFacts(CUTOFF, (Failure(v, "ENGINE", CUTOFF - timedelta(days=days), True),))
        criterion = _criteria(assess(facts))["HISTORY_DEPTH"]
        assert criterion.value == Decimal(days) and criterion.unit == "jours"
        assert criterion.met is met


def test_temporal_split_counts_both_sides_chronologically() -> None:
    v = uuid.uuid4()
    start = CUTOFF - timedelta(days=100)  # coupure à 70 jours
    failures = (
        Failure(v, "ENGINE", start, True),
        *(Failure(v, "ENGINE", start + timedelta(days=d), True) for d in (10, 20, 69, 70, 90)),
    )
    result = assess(ReadinessFacts(CUTOFF, failures), ReadinessParameters(min_labels_per_split=2))
    assert result.split_at == start + timedelta(days=70)
    split = _criteria(result)["TEMPORAL_SPLIT"]
    assert split.value == 2  # 4 avant la coupure, 2 après (la coupure appartient à la validation)
    assert split.met
    assert "entraînement 4, validation 2" in split.reason


def test_meter_regularity_uses_median_gap_and_only_active_vehicles() -> None:
    regular, sparse, single, retired = (uuid.uuid4() for _ in range(4))
    base = CUTOFF - timedelta(days=30)  # dernier relevé récent (D6 : âge maximal de 14 jours)
    facts = ReadinessFacts(
        CUTOFF,
        (),
        (
            VehicleMeters(regular, True, tuple(base + timedelta(days=7 * k) for k in range(5))),
            VehicleMeters(sparse, True, (base, base + timedelta(days=8), base + timedelta(days=16))),
            VehicleMeters(single, True, (base,)),
            VehicleMeters(retired, False, tuple(base + timedelta(days=k) for k in range(5))),
        ),
    )
    result = assess(facts)
    assert result.active_vehicles == 3 and result.regular_meter_vehicles == 1
    assert _criteria(result)["METER_REGULARITY"].value == Decimal("0.333")


def test_median_gap_days_edges() -> None:
    assert median_gap_days(()) is None
    assert median_gap_days((CUTOFF,)) is None
    unordered = (CUTOFF + timedelta(days=3), CUTOFF, CUTOFF + timedelta(hours=36))
    assert median_gap_days(unordered) == Decimal("1.50")


def test_deterministic_and_order_independent() -> None:
    facts = _rich_facts(provenance_known=False)
    shuffled = ReadinessFacts(CUTOFF, tuple(reversed(facts.failures)), tuple(reversed(facts.vehicles)))
    assert assess(facts).as_dict() == assess(shuffled).as_dict()


def test_invalid_inputs_are_refused() -> None:
    with pytest.raises(ValueError):
        assess(ReadinessFacts(datetime(2026, 12, 1)))
    with pytest.raises(ValueError):
        ReadinessParameters(split_share=Decimal("1"))
    with pytest.raises(ValueError):
        ReadinessParameters(min_history_days=0)
    with pytest.raises(ValueError):
        ReadinessParameters(min_regular_meter_share=Decimal("1.2"))


def test_history_depth_just_below_threshold_does_not_round_up_to_pass() -> None:
    v = uuid.uuid4()
    at = CUTOFF - timedelta(days=365) + timedelta(seconds=1)
    result = assess(ReadinessFacts(CUTOFF, (Failure(v, "ENGINE", at, True),)))
    criterion = _criteria(result)["HISTORY_DEPTH"]
    assert criterion.value == Decimal("365.00")  # arrondi de présentation, pas un seuil satisfait
    assert not criterion.met
    assert "avant arrondi" in criterion.reason


def test_meter_gap_threshold_is_checked_before_rounding_the_median() -> None:
    v = uuid.uuid4()
    start = CUTOFF - timedelta(days=20)  # dernier relevé récent (D6)
    # Trois mesures : 7 j et 7 j + 1 µs. La vraie médiane excède 7 j de 0,5 µs.
    times = (start, start + timedelta(days=7), start + timedelta(days=14, microseconds=1))
    assert median_gap_days(times) == Decimal("7.00")
    result = assess(ReadinessFacts(CUTOFF, (), (VehicleMeters(v, True, times),)))
    assert result.regular_meter_vehicles == 0
    assert not _criteria(result)["METER_REGULARITY"].met
    # La borne exacte reste inclusive.
    exact = (start, start + timedelta(days=7), start + timedelta(days=14))
    result = assess(ReadinessFacts(CUTOFF, (), (VehicleMeters(v, True, exact),)))
    assert result.regular_meter_vehicles == 1
    assert _criteria(result)["METER_REGULARITY"].met


def test_regular_meter_share_does_not_round_up_to_pass() -> None:
    start = CUTOFF - timedelta(days=10)  # dernier relevé récent (D6)
    times = (start, start + timedelta(days=7))
    vehicles = tuple(VehicleMeters(uuid.UUID(int=i + 1), True, times if i < 399 else ()) for i in range(499))
    result = assess(ReadinessFacts(CUTOFF, (), vehicles))
    criterion = _criteria(result)["METER_REGULARITY"]
    assert result.regular_meter_vehicles == 399
    assert criterion.value == Decimal("0.800")  # exactement 399/499 < 0,8
    assert not criterion.met
    # Seuil inclusif : exactement 4/5.
    result = assess(ReadinessFacts(CUTOFF, (), (*vehicles[:4], vehicles[-1])))
    assert _criteria(result)["METER_REGULARITY"].met


def test_duplicate_readings_at_the_same_instant_do_not_make_a_meter_regular() -> None:
    # Relevé saisi deux fois ou corrigé au même instant : l'écart nul ne doit pas faire baisser la médiane.
    v = uuid.uuid4()
    times = tuple(CUTOFF - timedelta(days=d) for d in (90, 90, 60, 60, 30, 30))
    assert median_gap_days(times) == Decimal("30.00")
    assert median_gap_days((CUTOFF, CUTOFF)) is None  # un seul instant observé
    result = assess(ReadinessFacts(CUTOFF, (), (VehicleMeters(v, True, times),)))
    assert result.regular_meter_vehicles == 0


def test_labelled_vehicle_moved_out_of_scope_is_not_counted_as_present() -> None:
    # Engins transférés depuis : leurs pannes restent dans la portée, pas eux (jamais « 2 engins sur 1 »).
    here, moved = uuid.uuid4(), uuid.uuid4()
    at = CUTOFF - timedelta(days=10)
    facts = ReadinessFacts(
        CUTOFF,
        (Failure(here, "ENGINE", at, True), Failure(moved, "ENGINE", at, True)),
        (VehicleMeters(here, True),),
    )
    criterion = _criteria(assess(facts))["VEHICLES_WITH_LABELS"]
    assert criterion.value == 2
    assert criterion.reason == "2 engins étiquetés, dont 1 absents de la portée actuelle (1 engins)"


def test_demo_data_is_never_taken_for_real_data() -> None:
    rich = _rich_facts(provenance_known=True)
    result = assess(ReadinessFacts(rich.cutoff, rich.failures, rich.vehicles, True, demo_data=True))
    criterion = _criteria(result)["PROVENANCE"]
    assert not criterion.met and "démonstration" in criterion.reason
    assert result.status == STATUS_DATA_ABSENT
