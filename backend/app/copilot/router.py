"""Copilote MineFleet (FINAL99 P11-05) : questions d'un registre fermé, en lecture seule (docs/AI_COPILOT.md).

La permission `supervision.copilot.ask` n'ouvre aucune donnée : chaque section de réponse exige la permission
de lecture de son écran d'origine sur le site choisi. Aucun texte libre : la question est un identifiant
validé, les seuls autres paramètres sont le site et la durée (7, 30 ou 90 jours).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.authz.dependencies import Authorized, Require, SettingsDep
from app.authz.routing import SecuredRoute
from app.copilot import service
from app.copilot.schemas import CopilotAnswer, CopilotCatalog, QuestionCode

router = APIRouter(tags=["copilote"], route_class=SecuredRoute)
Ask = Annotated[Authorized, Depends(Require("supervision.copilot.ask"))]


@router.get("/copilot/questions", response_model=CopilotCatalog)
def list_questions(auth: Ask, settings: SettingsDep) -> CopilotCatalog:
    """Registre des questions, avec les permissions de chaque section et l'état de la passerelle IA."""
    return service.catalog(auth, settings)


@router.get("/copilot/ask", response_model=CopilotAnswer)
def ask(
    auth: Ask,
    settings: SettingsDep,
    question: Annotated[QuestionCode, Query(description="Identifiant de question du registre.")],
    site_id: uuid.UUID | None = None,
    period_days: Annotated[int, Query(description="Durée de la période : 7, 30 ou 90 jours.")] = 30,
    with_ai: Annotated[
        bool, Query(description="Demande une reformulation IA (sans effet si la passerelle est coupée).")
    ] = False,
) -> CopilotAnswer:
    """Réponse calculée : sections lues dans les écrans d'origine, explication et recommandations fixes."""
    answer, facts = service.ask(auth, question=question, site_id=site_id, days=period_days, settings=settings)
    if with_ai and settings.ai_gateway_enabled:
        # La connexion PostgreSQL est rendue avant l'attente de la passerelle (comme la synthèse qualité).
        auth.db.rollback()
        answer.ai = service.explain_with_ai(settings, answer, facts)
    return answer
