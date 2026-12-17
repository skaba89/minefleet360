"""P9-14 : classement des suggestions comparé à la stratégie de référence, sur un jeu fictif.

Le jeu de données est construit ici (aucune donnée réelle). La comparaison vérifie seulement que
les deux ordres sont déterministes et diffèrent comme la règle l'annonce ; elle ne mesure aucun
gain opérationnel.
"""

import uuid

from app.dispatch.suggestion_ranking import CandidateFacts, baseline, capacity_status, rank, rank_changes


def _c(
    n: int, fleet: str, *, distance: int | None, missions: int = 0, rated: int | None = None
) -> CandidateFacts:
    return CandidateFacts(
        vehicle_assignment_id=uuid.UUID(int=n),
        vehicle_id=uuid.UUID(int=100 + n),
        driver_id=uuid.UUID(int=200 + n),
        fleet_number=fleet,
        fleet_number_norm=fleet.lower(),
        rated_payload_kg=rated,
        distance_m=distance,
        recent_missions=missions,
    )


# Jeu fictif : cinq camions d'un même site.
CAM01 = _c(1, "CAM-01", distance=None)  # pas de position fraîche
CAM02 = _c(2, "CAM-02", distance=2400, missions=1)
CAM03 = _c(3, "CAM-03", distance=350, missions=4)
CAM04 = _c(4, "CAM-04", distance=350, missions=0)
CAM05 = _c(5, "CAM-05", distance=2400, missions=1)
FLEET = [CAM03, CAM05, CAM01, CAM04, CAM02]


def _fleet(order: list[CandidateFacts]) -> list[str]:
    return [c.fleet_number for c in order]


def test_ranking_compared_with_first_available_by_fleet_number() -> None:
    reference = baseline(FLEET)
    ranked = rank(FLEET, payload_kg=None)

    assert _fleet(reference) == ["CAM-01", "CAM-02", "CAM-03", "CAM-04", "CAM-05"]
    # Distance connue d'abord (croissante), puis moins de missions récentes, puis numéro de parc ;
    # la distance inconnue (CAM-01) n'est jamais estimée : elle passe en dernier.
    assert _fleet(ranked) == ["CAM-04", "CAM-03", "CAM-02", "CAM-05", "CAM-01"]
    assert sorted(c.vehicle_assignment_id for c in ranked) == sorted(
        c.vehicle_assignment_id for c in reference
    )
    assert rank_changes(ranked, reference) == 5  # tous changent de rang sur ce jeu fictif


def test_ranking_is_deterministic_whatever_the_input_order() -> None:
    expected = _fleet(rank(FLEET, payload_kg=None))
    for shift in range(len(FLEET)):
        shuffled = FLEET[shift:] + FLEET[:shift]
        assert _fleet(rank(shuffled, payload_kg=None)) == expected
        assert _fleet(baseline(shuffled)) == ["CAM-01", "CAM-02", "CAM-03", "CAM-04", "CAM-05"]


def test_identical_facts_fall_back_to_the_reference_order() -> None:
    same = [_c(9, "CAM-09", distance=None), _c(7, "CAM-07", distance=None), _c(8, "CAM-08", distance=None)]
    assert _fleet(rank(same, payload_kg=None)) == _fleet(baseline(same))
    assert rank_changes(rank(same, payload_kg=None), baseline(same)) == 0


def test_capacity_is_checked_only_when_known() -> None:
    assert capacity_status(None, None) == "NOT_REQUESTED"
    assert capacity_status(40_000, None) == "NOT_REQUESTED"
    assert capacity_status(None, 30_000) == "UNKNOWN"
    assert capacity_status(30_000, 30_000) == "SUFFICIENT"
    assert capacity_status(20_000, 30_000) == "INSUFFICIENT"

    small = _c(1, "CAM-01", distance=10, rated=20_000)  # le plus proche, mais trop petit
    unknown = _c(2, "CAM-02", distance=50)  # capacité non renseignée : « non vérifiée »
    big = _c(3, "CAM-03", distance=900, rated=60_000)
    ranked = rank([small, unknown, big], payload_kg=30_000)
    # Capacité insuffisante : jamais classée. Capacité vérifiée avant capacité inconnue.
    assert _fleet(ranked) == ["CAM-03", "CAM-02"]
    # Sans charge prévue, la capacité ne départage pas.
    assert _fleet(rank([small, unknown, big], payload_kg=None)) == ["CAM-01", "CAM-02", "CAM-03"]
