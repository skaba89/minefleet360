"""Suggestions de dispatching exposées en lecture seule (P8-13), explicables, jamais appliquées.

Réutilise le vivier vérifié du lot 13 (`smart_pool.eligible_pool`) et ses raisons lisibles
(`smart_recommendations`). Aucune écriture : ni affectation, ni mission, ni réservation, ni audit.

Classement : aucun. Le classement par temps de trajet (`recommend_from_pool`) exige une estimation
d'un calculateur d'itinéraire fiable ; aucun n'est branché. Les candidats sont donc rendus dans un
ordre stable (identifiant d'affectation) qui ne porte aucune priorité, et la réponse le dit.
Aucune comparaison à une stratégie de référence n'est calculée : aucun gain n'est annoncé.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select, true

from app.assignment.contracts import AssignmentFacts, running_blockers
from app.assignment.models import VehicleAssignment
from app.authz.dependencies import Authorized
from app.core.errors import AppError
from app.dispatch.models import Mission
from app.dispatch.smart_pool import eligible_pool
from app.dispatch.smart_recommendations import REASON_HUMAN, REASON_IDLE_UNMEASURED, REASON_POOL
from app.organization.contracts import site_in_scope

HUMAN_NOTICE = "Suggestion à valider par un humain : aucune affectation ni mission n'est créée"
RANKING_NOTICE = (
    "Aucun classement : aucun calculateur d'itinéraire fiable n'est branché. L'ordre affiché "
    "(identifiant d'affectation) ne traduit aucune priorité."
)
BASELINE_NOTICE = (
    "Comparaison à une stratégie de référence (ordre d'arrivée) non calculée : aucun gain n'est annoncé."
)
REASON_ETA_UNKNOWN = "Temps de trajet non estimé : aucun calculateur d'itinéraire fiable branché"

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
# Contraintes que le calcul ne vérifie pas : le régulateur les contrôle lui-même.
CONSTRAINTS_NOT_EVALUATED = (
    "Capacité de charge : non vérifiée (la mission ne porte pas de charge à transporter)",
    "Restrictions de piste (masse, gabarit, pente) : non vérifiées sans itinéraire",
    "Temps de trajet : non estimé",
    "Temps d'inactivité : non mesuré",
)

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


class DispatchSuggestion(BaseModel):
    vehicle_assignment_id: uuid.UUID
    vehicle_id: uuid.UUID
    driver_id: uuid.UUID
    rank: None = None
    eta_seconds: None = None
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
    requires_human_validation: Literal[True] = True
    notice: str = HUMAN_NOTICE
    ranking: str = RANKING_NOTICE
    baseline_comparison: str = BASELINE_NOTICE
    suggestions: list[DispatchSuggestion]
    excluded: list[DispatchExclusion]


def _exclusions(
    auth: Authorized, site_id: uuid.UUID, offered: set[uuid.UUID], now: datetime
) -> list[DispatchExclusion]:
    """Affectations en cours du site non suggérées, avec leurs motifs (lecture seule, bornée)."""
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


def dispatch_suggestions(auth: Authorized, site_id: uuid.UUID) -> DispatchSuggestionsOut:
    """Candidats éligibles du site et motifs d'exclusion ; rien n'est écrit ni réservé.

    Site d'un autre tenant, inexistant ou hors portée : 404 indiscernable (avant tout contrôle de
    permission fine, pour ne pas révéler son existence).
    """
    site = site_in_scope(auth.db, auth.scope, site_id)
    if site is None or site.tenant_id != auth.tenant_id:
        raise AppError("NOT_FOUND")
    now = auth.clock.now()
    pool = eligible_pool(auth, site_id, limit=_LIMIT)
    reasons = [REASON_POOL, REASON_ETA_UNKNOWN, REASON_IDLE_UNMEASURED, REASON_HUMAN]
    suggestions = [
        DispatchSuggestion(
            vehicle_assignment_id=facts.vehicle_assignment_id,
            vehicle_id=facts.vehicle_id,
            driver_id=facts.driver_id,
            reasons=list(reasons),
            constraints_met=list(CONSTRAINTS_MET),
            constraints_not_evaluated=list(CONSTRAINTS_NOT_EVALUATED),
        )
        for facts in pool
    ]
    offered = {facts.vehicle_assignment_id for facts in pool}
    return DispatchSuggestionsOut(
        site_id=site_id,
        generated_at=now,
        suggestions=suggestions,
        excluded=_exclusions(auth, site_id, offered, now),
    )
