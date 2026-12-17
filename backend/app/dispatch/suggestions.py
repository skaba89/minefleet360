"""Suggestions de dispatching exposées en lecture seule (P8-13, classées par P9-14), jamais appliquées.

Réutilise le vivier vérifié du lot 13 (`smart_pool.eligible_pool`) et ses raisons lisibles
(`smart_recommendations`). Aucune écriture : ni affectation, ni mission, ni réservation, ni audit.

Classement (P9-14) : déterministe, à partir des seules données existantes, détaillé dans
`suggestion_ranking` et `docs/DISPATCH_STATISTIQUES_ET_RECOMMANDATIONS.md` § 4. Le temps de trajet
n'est pas estimé : aucun calculateur d'itinéraire fiable n'est branché, et `smart_eta` interdit de le
déduire d'une distance à vol d'oiseau ou d'une vitesse instantanée. Une stratégie de référence
(premier engin disponible par numéro de parc) est rendue à côté du classement ; aucun gain n'est annoncé.
"""

import uuid
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select, text, true

from app.assignment.contracts import AssignmentFacts, running_blockers
from app.assignment.models import VehicleAssignment
from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError
from app.dispatch.models import Mission
from app.dispatch.smart_pool import eligible_pool
from app.dispatch.smart_recommendations import REASON_HUMAN, REASON_POOL
from app.dispatch.suggestion_ranking import (
    CandidateFacts,
    Capacity,
    baseline,
    capacity_status,
    rank,
    rank_changes,
)
from app.fleet.gps_history import FRESH, haversine_m
from app.fleet.gps_models import FleetGpsPosition
from app.fleet.models import Vehicle
from app.organization.contracts import site_in_scope

HUMAN_NOTICE = "Suggestion à valider par un humain : aucune affectation ni mission n'est créée"
RANKING_NOTICE = (
    "Classement déterministe, sans affectation automatique : capacité nominale suffisante (si une "
    "charge prévue est saisie), puis distance à vol d'oiseau depuis la dernière position GPS fraîche "
    "(distance inconnue en dernier), puis moins de missions récentes, puis numéro de parc. "
    "Le temps de trajet n'est pas estimé."
)
BASELINE_STRATEGY = "Stratégie de référence : premier engin disponible par numéro de parc"
REASON_ETA_UNKNOWN = "Temps de trajet non estimé : aucun calculateur d'itinéraire fiable branché"
ETA_UNAVAILABLE = (
    "Aucun calculateur d'itinéraire fiable n'est branché ; une distance à vol d'oiseau ou une vitesse "
    "instantanée ne donnent pas un temps de trajet fiable"
)
# Fenêtre glissante de la charge de travail récente (missions non annulées de l'engin ou du conducteur).
RECENT_WINDOW = timedelta(hours=12)

# Contraintes vérifiées pour tout candidat du vivier (règles de `eligible_pool` et `running_blockers`).
CONSTRAINTS_MET = (
    "Affectation active, commencée et non terminée sur ce site",
    "Engin disponible : ni en maintenance, ni immobilisé, ni hors service",
    "Conducteur actif : ni suspendu (y compris sur décision HSE), ni indisponible",
    "Restrictions HSE respectées : aucun engin immobilisé ni conducteur suspendu n'est proposé",
    "Permis de conduire valide et de la catégorie de l'engin",
    "Habilitations du conducteur valides",
    "Documents réglementaires de l'engin valides",
    "Aucune mission non terminée n'occupe l'engin ou le conducteur",
)
CAPACITY_MET = "Capacité nominale de l'engin suffisante pour la charge prévue saisie"
CAPACITY_NOT_REQUESTED = "Capacité de charge : non vérifiée (aucune charge prévue saisie)"
CAPACITY_UNKNOWN = "Capacité de charge : non vérifiée (capacité nominale de l'engin non renseignée)"
# Contraintes que le calcul ne vérifie jamais : le régulateur les contrôle lui-même.
CONSTRAINTS_NOT_EVALUATED = (
    "Restrictions de piste (masse, gabarit, pente) : non vérifiées sans itinéraire",
    "Temps de trajet : non estimé",
    "Temps d'inactivité : non mesuré",
)

DISTANCE_NO_REFERENCE = "Point de référence du site non renseigné : distance non calculée"
DISTANCE_NOT_AUTHORIZED = "Lecture des positions GPS non autorisée sur ce site : distance non calculée"
DISTANCE_NO_POSITION = "Aucune position GPS connue : distance non calculée"
DISTANCE_STALE = (
    f"Dernière position GPS trop ancienne (plus de {int(FRESH.total_seconds() // 60)} min) : non utilisée"
)
DISTANCE_OTHER_SITE = "Dernière position GPS relevée sur un autre site : non utilisée"
DISTANCE_CLOCK_SKEW = "Horloge de l'équipement GPS suspecte : position non utilisée"

MISSION_IN_PROGRESS = "MISSION_IN_PROGRESS"
EXCLUSION_LABELS = {
    MISSION_IN_PROGRESS: "Engin ou conducteur déjà pris par une mission non terminée",
    "ASSIGNMENT_NOT_ACTIVE": "Affectation non active",
    "ASSIGNMENT_ENDED": "Affectation terminée",
    "REFERENCE_NOT_FOUND": "Engin ou conducteur introuvable",
    "DRIVER_NOT_ACTIVE": "Conducteur non actif (suspendu, y compris sur décision HSE, ou indisponible)",
    "VEHICLE_NOT_AVAILABLE": "Engin non disponible (maintenance, immobilisation ou hors service)",
    "LICENSE_EXPIRED": "Permis absent, expiré ou de catégorie inadaptée",
    "QUALIFICATION_EXPIRED": "Habilitation absente ou expirée",
    "VEHICLE_DOCUMENT_EXPIRED": "Document réglementaire de l'engin expiré ou pas encore valide",
    "VEHICLE_DOCUMENT_MISSING": "Document réglementaire de l'engin manquant",
}
_LIMIT = 100

CriterionCode = Literal[
    "ELIGIBILITY", "CAPACITY", "DISTANCE", "RECENT_WORKLOAD", "FLEET_NUMBER", "TRAVEL_TIME", "IDLE_TIME"
]


class SuggestionCriterion(BaseModel):
    """Un critère du calcul : vérifié ou non, utilisé ou non pour le classement, avec sa valeur."""

    code: CriterionCode
    label: str
    verified: bool
    used_for_ranking: bool
    value: str | None


class DispatchSuggestion(BaseModel):
    vehicle_assignment_id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    fleet_number: str
    rank: int
    baseline_rank: int
    eta_seconds: None = None
    eta_unavailable_reason: str = ETA_UNAVAILABLE
    distance_m: int | None
    distance_unavailable_reason: str | None
    gps_age_seconds: int | None
    rated_payload_kg: int | None
    capacity: Capacity
    recent_missions: int
    criteria: list[SuggestionCriterion]
    reasons: list[str]
    constraints_met: list[str]
    constraints_not_evaluated: list[str]
    requires_human_validation: Literal[True] = True


class DispatchExclusion(BaseModel):
    vehicle_assignment_id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    reasons: list[str]


class DispatchSuggestionsOut(BaseModel):
    site_id: uuid.UUID
    generated_at: datetime
    payload_kg: int | None
    requires_human_validation: Literal[True] = True
    notice: str = HUMAN_NOTICE
    ranking: str = RANKING_NOTICE
    baseline_strategy: str = BASELINE_STRATEGY
    baseline_comparison: str
    suggestions: list[DispatchSuggestion]
    excluded: list[DispatchExclusion]


def _exclusions(
    auth: Authorized, site_id: uuid.UUID, offered: set[uuid.UUID], now: datetime
) -> list[DispatchExclusion]:
    """Affectations en cours du site hors vivier, avec leurs motifs (lecture seule, bornée)."""
    rows = auth.db.execute(
        select(VehicleAssignment)
        .where(
            VehicleAssignment.tenant_id == auth.tenant_id,
            VehicleAssignment.site_id == site_id,
            VehicleAssignment.status == "ACTIVE",
            VehicleAssignment.valid_from <= now,
            (VehicleAssignment.valid_to.is_(None)) | (VehicleAssignment.valid_to > now),
            VehicleAssignment.vehicle_assignment_id.not_in(offered) if offered else true(),
        )
        .order_by(VehicleAssignment.vehicle_assignment_id)
        .limit(_LIMIT)
    ).scalars()
    result: list[DispatchExclusion] = []
    for row in rows:
        facts = AssignmentFacts(
            row.vehicle_assignment_id,
            row.site_id,
            row.vehicle_id,
            row.driver_id,
            row.status,
            row.valid_from,
            row.valid_to,
        )
        codes = list(dict.fromkeys(running_blockers(auth.db, facts, now)))
        busy = auth.db.execute(
            select(Mission.mission_id)
            .where(
                Mission.tenant_id == auth.tenant_id,
                Mission.status.not_in(("COMPLETED", "CANCELLED")),
                (Mission.vehicle_id == row.vehicle_id) | (Mission.driver_id == row.driver_id),
            )
            .limit(1)
        ).first()
        if busy is not None:
            codes.insert(0, MISSION_IN_PROGRESS)
        labels = [EXCLUSION_LABELS.get(code, code) for code in codes] or [
            "Écartée par une règle du vivier au moment du calcul"
        ]
        result.append(
            DispatchExclusion(
                vehicle_assignment_id=row.vehicle_assignment_id,
                vehicle_id=row.vehicle_id,
                driver_id=row.driver_id,
                reasons=labels,
            )
        )
    return result


def _site_reference(auth: Authorized, site_id: uuid.UUID) -> tuple[float, float] | None:
    """Point de référence du site (`site.location`), s'il est renseigné ; jamais déduit."""
    row = auth.db.execute(
        text(
            "SELECT ST_Y(location::geometry) AS lat, ST_X(location::geometry) AS lon FROM site "
            "WHERE tenant_id = :tenant AND site_id = :site AND location IS NOT NULL"
        ),
        {"tenant": auth.tenant_id, "site": site_id},
    ).first()
    return None if row is None else (float(row.lat), float(row.lon))


def _gps_allowed(auth: Authorized, site_id: uuid.UUID) -> bool:
    scope = evaluate(auth.principal, "fleet.vehicle.read")
    return scope is not None and scope.covers_site(site_id)


def _vehicles_and_positions(
    auth: Authorized, vehicle_ids: list[uuid.UUID], now: datetime, with_gps: bool
) -> dict[uuid.UUID, tuple[Vehicle, FleetGpsPosition | None]]:
    """Engins du tenant et leur dernière position relevée au plus tard maintenant (lecture indexée)."""
    vehicles = auth.db.execute(
        select(Vehicle).where(Vehicle.tenant_id == auth.tenant_id, Vehicle.vehicle_id.in_(vehicle_ids))
    ).scalars()
    result: dict[uuid.UUID, tuple[Vehicle, FleetGpsPosition | None]] = {}
    for vehicle in vehicles:
        position = None
        if with_gps:
            position = auth.db.execute(
                select(FleetGpsPosition)
                .where(
                    FleetGpsPosition.tenant_id == auth.tenant_id,
                    FleetGpsPosition.vehicle_id == vehicle.vehicle_id,
                    FleetGpsPosition.recorded_at <= now,
                )
                .order_by(
                    FleetGpsPosition.recorded_at.desc(),
                    FleetGpsPosition.received_at.desc(),
                    FleetGpsPosition.gps_position_id.desc(),
                )
                .limit(1)
            ).scalar_one_or_none()
        result[vehicle.vehicle_id] = (vehicle, position)
    return result


def _distance(
    position: FleetGpsPosition | None,
    reference: tuple[float, float] | None,
    site_id: uuid.UUID,
    now: datetime,
    with_gps: bool,
) -> tuple[int | None, str | None, int | None]:
    """Distance à vol d'oiseau (m), motif d'indisponibilité, âge de la position utilisée (s)."""
    if not with_gps:
        return None, DISTANCE_NOT_AUTHORIZED, None
    if position is None:
        return None, DISTANCE_NO_POSITION, None
    age = now - position.recorded_at
    if position.site_id != site_id:
        return None, DISTANCE_OTHER_SITE, None
    if position.clock_skew_suspect:
        return None, DISTANCE_CLOCK_SKEW, None
    if age > FRESH:
        return None, DISTANCE_STALE, None
    if reference is None:
        return None, DISTANCE_NO_REFERENCE, None
    meters = haversine_m(position.latitude, position.longitude, reference[0], reference[1])
    return round(meters), None, max(0, round(age.total_seconds()))


def _recent_workload(auth: Authorized, pool: list[AssignmentFacts], now: datetime) -> dict[uuid.UUID, int]:
    """Missions non annulées de l'engin OU du conducteur dont le début prévu est dans la fenêtre récente."""
    if not pool:
        return {}
    vehicles = {f.vehicle_id for f in pool}
    drivers = {f.driver_id for f in pool}
    rows = auth.db.execute(
        select(Mission.mission_id, Mission.vehicle_id, Mission.driver_id).where(
            Mission.tenant_id == auth.tenant_id,
            Mission.status != "CANCELLED",
            Mission.planned_start > now - RECENT_WINDOW,
            Mission.planned_start <= now,
            Mission.vehicle_id.in_(vehicles) | Mission.driver_id.in_(drivers),
        )
    ).all()
    return {
        f.vehicle_assignment_id: sum(
            1 for row in rows if row.vehicle_id == f.vehicle_id or row.driver_id == f.driver_id
        )
        for f in pool
    }


def _distance_text(meters: int) -> str:
    if meters < 1000:
        return f"{meters} m"
    return f"{meters / 1000:.1f} km".replace(".", ",")


def _capacity_text(capacity: Capacity, rated: int | None, payload_kg: int | None) -> str:
    if capacity == "SUFFICIENT":
        return f"Capacité nominale {rated} kg ≥ charge prévue {payload_kg} kg"
    if capacity == "UNKNOWN":
        return CAPACITY_UNKNOWN
    return CAPACITY_NOT_REQUESTED


def _criteria(
    c: CandidateFacts,
    capacity: Capacity,
    payload_kg: int | None,
    distance_reason: str | None,
    gps_age: int | None,
) -> list[SuggestionCriterion]:
    hours = int(RECENT_WINDOW.total_seconds() // 3600)
    distance_value = (
        f"{_distance_text(c.distance_m)} du point de référence du site (position relevée il y a {gps_age} s)"
        if c.distance_m is not None
        else distance_reason
    )
    return [
        SuggestionCriterion(
            code="ELIGIBILITY",
            label="Disponibilité engin et conducteur, permis, habilitations, HSE, documents",
            verified=True,
            used_for_ranking=False,
            value="Conditions du vivier respectées (filtre, pas de tri)",
        ),
        SuggestionCriterion(
            code="CAPACITY",
            label="Capacité de charge",
            verified=capacity == "SUFFICIENT",
            used_for_ranking=payload_kg is not None,
            value=_capacity_text(capacity, c.rated_payload_kg, payload_kg),
        ),
        SuggestionCriterion(
            code="DISTANCE",
            label="Distance à vol d'oiseau depuis la dernière position GPS fraîche",
            verified=c.distance_m is not None,
            used_for_ranking=True,
            value=distance_value,
        ),
        SuggestionCriterion(
            code="RECENT_WORKLOAD",
            label=f"Charge de travail : missions de l'engin ou du conducteur sur les {hours} dernières h",
            verified=True,
            used_for_ranking=True,
            value=f"{c.recent_missions} mission(s) ; aucune en cours",
        ),
        SuggestionCriterion(
            code="FLEET_NUMBER",
            label="Numéro de parc (départage stable)",
            verified=True,
            used_for_ranking=True,
            value=c.fleet_number,
        ),
        SuggestionCriterion(
            code="TRAVEL_TIME",
            label="Temps de trajet",
            verified=False,
            used_for_ranking=False,
            value=None,
        ),
        SuggestionCriterion(
            code="IDLE_TIME", label="Temps d'inactivité", verified=False, used_for_ranking=False, value=None
        ),
    ]


def dispatch_suggestions(
    auth: Authorized, site_id: uuid.UUID, payload_kg: int | None = None
) -> DispatchSuggestionsOut:
    """Candidats éligibles du site classés, motifs d'exclusion ; rien n'est écrit ni réservé.

    Site d'un autre tenant, inexistant ou hors portée : 404 indiscernable (avant tout contrôle de
    permission fine, pour ne pas révéler son existence).
    """
    site = site_in_scope(auth.db, auth.scope, site_id)
    if site is None or site.tenant_id != auth.tenant_id:
        raise AppError("NOT_FOUND")
    now = auth.clock.now()
    pool = eligible_pool(auth, site_id, limit=_LIMIT)
    with_gps = _gps_allowed(auth, site_id)
    reference = _site_reference(auth, site_id)
    loaded = _vehicles_and_positions(auth, [f.vehicle_id for f in pool], now, with_gps)
    workload = _recent_workload(auth, pool, now)

    candidates: list[CandidateFacts] = []
    distance_info: dict[uuid.UUID, tuple[str | None, int | None]] = {}
    for facts in pool:
        if facts.vehicle_id not in loaded:
            continue  # engin illisible : rien n'est inventé, le vivier reste juge
        vehicle, position = loaded[facts.vehicle_id]
        meters, reason, age = _distance(position, reference, site_id, now, with_gps)
        distance_info[facts.vehicle_assignment_id] = (reason, age)
        candidates.append(
            CandidateFacts(
                vehicle_assignment_id=facts.vehicle_assignment_id,
                vehicle_id=facts.vehicle_id,
                driver_id=facts.driver_id,
                fleet_number=vehicle.fleet_number,
                fleet_number_norm=vehicle.fleet_number_norm,
                rated_payload_kg=vehicle.rated_payload_kg,
                distance_m=meters,
                recent_missions=workload.get(facts.vehicle_assignment_id, 0),
            )
        )

    ranked = rank(candidates, payload_kg)
    reference_order = baseline(ranked)
    baseline_rank = {c.vehicle_assignment_id: i + 1 for i, c in enumerate(reference_order)}
    suggestions: list[DispatchSuggestion] = []
    for index, c in enumerate(ranked, start=1):
        capacity = capacity_status(c.rated_payload_kg, payload_kg)
        reason, age = distance_info[c.vehicle_assignment_id]
        criteria = _criteria(c, capacity, payload_kg, reason, age)
        not_evaluated = list(CONSTRAINTS_NOT_EVALUATED)
        met = list(CONSTRAINTS_MET)
        if capacity == "SUFFICIENT":
            met.append(CAPACITY_MET)
        else:
            not_evaluated.insert(0, _capacity_text(capacity, c.rated_payload_kg, payload_kg))
        if c.distance_m is None and reason is not None:
            not_evaluated.insert(1 if capacity != "SUFFICIENT" else 0, reason)
        suggestions.append(
            DispatchSuggestion(
                vehicle_assignment_id=c.vehicle_assignment_id,
                vehicle_id=c.vehicle_id,
                driver_id=c.driver_id,
                fleet_number=c.fleet_number,
                rank=index,
                baseline_rank=baseline_rank[c.vehicle_assignment_id],
                distance_m=c.distance_m,
                distance_unavailable_reason=reason,
                gps_age_seconds=age,
                rated_payload_kg=c.rated_payload_kg,
                capacity=capacity,
                recent_missions=c.recent_missions,
                criteria=criteria,
                reasons=[
                    f"Rang {index} sur {len(ranked)} (stratégie de référence : rang "
                    f"{baseline_rank[c.vehicle_assignment_id]})",
                    REASON_POOL,
                    *(f"{k.label} : {k.value}" for k in criteria[1:5] if k.value is not None),
                    REASON_ETA_UNKNOWN,
                    REASON_HUMAN,
                ],
                constraints_met=met,
                constraints_not_evaluated=not_evaluated,
            )
        )

    ranked_ids = {c.vehicle_assignment_id for c in ranked}
    capacity_excluded = [
        DispatchExclusion(
            vehicle_assignment_id=c.vehicle_assignment_id,
            vehicle_id=c.vehicle_id,
            driver_id=c.driver_id,
            reasons=[f"Capacité nominale insuffisante : {c.rated_payload_kg} kg < {payload_kg} kg prévus"],
        )
        for c in sorted(candidates, key=lambda x: str(x.vehicle_assignment_id))
        if c.vehicle_assignment_id not in ranked_ids
    ]
    changed = rank_changes(ranked, reference_order)
    comparison = (
        f"{changed} suggestion(s) sur {len(ranked)} changent de rang par rapport à la stratégie de "
        "référence. Aucun gain opérationnel n'est mesuré ni annoncé."
    )
    offered = {facts.vehicle_assignment_id for facts in pool}
    return DispatchSuggestionsOut(
        site_id=site_id,
        generated_at=now,
        payload_kg=payload_kg,
        baseline_comparison=comparison,
        suggestions=suggestions,
        excluded=capacity_excluded + _exclusions(auth, site_id, offered, now),
    )
