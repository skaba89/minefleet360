"""Classement déterministe et explicable des suggestions de dispatching (P9-14), sans base de données.

Le classement ne porte que sur des candidats déjà retenus par le vivier vérifié (`smart_pool`) :
disponibilité de l'engin et du conducteur, permis, habilitations, restrictions HSE, documents
réglementaires et absence de mission en cours sont des FILTRES, pas des critères de tri.

Clé de tri, dans cet ordre (premier critère discriminant gagnant) :

1. capacité de charge — seulement si une charge prévue est fournie : capacité nominale suffisante
   d'abord, capacité inconnue (« non vérifiée ») ensuite ; une capacité insuffisante est écartée
   avant le classement ;
2. distance à vol d'oiseau entre la dernière position GPS FRAÎCHE de l'engin et le point de
   référence du site — croissante ; une distance inconnue (pas de position fraîche, pas de point de
   référence, lecture GPS non autorisée) est classée après toute distance connue, jamais estimée ;
3. charge de travail récente — nombre de missions non annulées de l'engin ou du conducteur sur la
   fenêtre glissante récente, croissant ;
4. numéro de parc normalisé, puis identifiant d'affectation : départage stable.

Stratégie de référence : « premier engin disponible par numéro de parc » (ordre lexical du numéro de
parc normalisé, puis identifiant d'affectation). Elle sert de point de comparaison ; aucun gain
opérationnel n'est mesuré ni annoncé.
"""

import uuid
from dataclasses import dataclass
from typing import Literal

Capacity = Literal["SUFFICIENT", "INSUFFICIENT", "UNKNOWN", "NOT_REQUESTED"]


@dataclass(frozen=True)
class CandidateFacts:
    """Faits d'un candidat du vivier, chargés côté serveur ; aucun n'est déduit ni inventé."""

    vehicle_assignment_id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    fleet_number: str
    fleet_number_norm: str
    rated_payload_kg: int | None
    # Distance en mètres, seulement depuis une position GPS fraîche et un point de référence connu.
    distance_m: int | None
    recent_missions: int


def capacity_status(rated_payload_kg: int | None, payload_kg: int | None) -> Capacity:
    if payload_kg is None:
        return "NOT_REQUESTED"
    if rated_payload_kg is None:
        return "UNKNOWN"
    return "SUFFICIENT" if rated_payload_kg >= payload_kg else "INSUFFICIENT"


_CAPACITY_ORDER: dict[Capacity, int] = {"SUFFICIENT": 0, "NOT_REQUESTED": 0, "UNKNOWN": 1, "INSUFFICIENT": 2}


def ranking_key(candidate: CandidateFacts, payload_kg: int | None) -> tuple[int, int, int, int, str, str]:
    capacity = capacity_status(candidate.rated_payload_kg, payload_kg)
    distance = candidate.distance_m
    return (
        _CAPACITY_ORDER[capacity],
        1 if distance is None else 0,
        0 if distance is None else distance,
        candidate.recent_missions,
        candidate.fleet_number_norm,
        str(candidate.vehicle_assignment_id),
    )


def rank(candidates: list[CandidateFacts], payload_kg: int | None) -> list[CandidateFacts]:
    """Classement des candidats compatibles ; une capacité insuffisante n'est jamais classée."""
    kept = [c for c in candidates if capacity_status(c.rated_payload_kg, payload_kg) != "INSUFFICIENT"]
    return sorted(kept, key=lambda c: ranking_key(c, payload_kg))


def baseline(candidates: list[CandidateFacts]) -> list[CandidateFacts]:
    """Stratégie de référence : premier engin disponible par numéro de parc, puis identifiant."""
    return sorted(candidates, key=lambda c: (c.fleet_number_norm, str(c.vehicle_assignment_id)))


def rank_changes(ranked: list[CandidateFacts], reference: list[CandidateFacts]) -> int:
    """Nombre de candidats dont le rang diffère de celui de la stratégie de référence."""
    position = {c.vehicle_assignment_id: i for i, c in enumerate(reference)}
    return sum(1 for i, c in enumerate(ranked) if position[c.vehicle_assignment_id] != i)
