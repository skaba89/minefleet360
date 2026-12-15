"""Internal advisory composition; not an HTTP contract or a route provider."""

import math
from collections import Counter
from datetime import datetime
from uuid import UUID

from app.assignment.contracts import AssignmentFacts
from app.dispatch.smart_eta import RouteEstimate, usable_eta
from app.dispatch.smart_ranking import DispatchCandidate, rank_candidates

# Raisons affichables : faits vérifiés et limites connues, jamais une appréciation d'une personne.
REASON_POOL = "Affectation active sur ce site, sans blocage connu au calcul du vivier"
REASON_IDLE_UNMEASURED = "Temps d'inactivité non mesuré : aucun départage sur ce critère"
REASON_HUMAN = "Suggestion à valider par un régulateur : aucune affectation n'est créée"


def _travel(seconds: int) -> str:
    # Arrondi à la minute supérieure : une estimation optimiste tromperait plus qu'une prudente.
    if seconds == 0:
        return "Temps de trajet estimé : déjà sur place"
    return f"Temps de trajet estimé : {math.ceil(seconds / 60)} min"


def _evidence(estimate: RouteEstimate, now: datetime) -> str:
    age = max(0, round((now - estimate.position_recorded_at).total_seconds()))
    return f"Estimation du calculateur d'itinéraire, position relevée il y a {age} s"


def explain(estimate: RouteEstimate, eta_seconds: int, now: datetime) -> tuple[str, ...]:
    """Raisons d'une suggestion, à partir des seuls faits qui l'ont produite."""
    return (REASON_POOL, _travel(eta_seconds), _evidence(estimate, now), REASON_IDLE_UNMEASURED, REASON_HUMAN)


def recommend_from_pool(
    pool: list[AssignmentFacts],
    estimates: list[RouteEstimate],
    *,
    tenant_id: UUID,
    site_id: UUID,
    destination_id: UUID,
    now: datetime,
) -> list[DispatchCandidate]:
    """Consume only server-authorized pool facts and trusted provider estimates.

    Unknown or ambiguous route evidence is excluded. Idle time is not yet measured:
    all candidates receive the same neutral tie-break value, not a measured idle time.
    The result is advisory and does not reserve a vehicle or driver. Each candidate carries
    readable French reasons built from the facts that produced it.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        return []
    scoped = [
        estimate
        for estimate in estimates
        if estimate.tenant_id == tenant_id
        and estimate.site_id == site_id
        and estimate.destination_id == destination_id
    ]
    counts = Counter(estimate.vehicle_id for estimate in scoped)
    by_vehicle = {estimate.vehicle_id: estimate for estimate in scoped}
    pool_counts = Counter(facts.vehicle_id for facts in pool if facts.site_id == site_id)
    candidates: list[DispatchCandidate] = []
    for facts in pool:
        if facts.site_id != site_id or facts.status != "ACTIVE" or pool_counts[facts.vehicle_id] != 1:
            continue
        if facts.valid_from.tzinfo is None or facts.valid_from.utcoffset() is None:
            continue
        end = facts.valid_to
        if end is not None and (end.tzinfo is None or end.utcoffset() is None):
            continue
        if facts.valid_from > now or (end is not None and end <= now):
            continue
        estimate = by_vehicle.get(facts.vehicle_id)
        if estimate is None or counts[facts.vehicle_id] != 1:
            continue
        eta = usable_eta(
            estimate,
            tenant_id=tenant_id,
            site_id=site_id,
            vehicle_id=facts.vehicle_id,
            destination_id=destination_id,
            now=now,
        )
        if eta is None:
            continue
        candidates.append(
            DispatchCandidate(
                facts.vehicle_assignment_id,
                tenant_id,
                site_id,
                True,
                True,
                True,
                eta,
                0,
                explain(estimate, eta, now),
            )
        )
    return rank_candidates(candidates, tenant_id=tenant_id, site_id=site_id)
