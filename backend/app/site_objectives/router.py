"""Objectifs par site et par indicateur (FINAL99 P7, lot 17) : docs/OBJECTIFS_SITES.md."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.site_objectives import service
from app.site_objectives.schemas import EvaluationOut, ObjectiveCreate, ObjectiveVersion, SiteObjectivesOut

router = APIRouter(tags=["objectifs par site"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("site.objective.read"))]
Manage = Annotated[Authorized, Depends(Require("site.objective.manage"))]


@router.get("/sites/{site_id}/objectives", response_model=SiteObjectivesOut)
def read_objectives(site_id: uuid.UUID, auth: Read) -> SiteObjectivesOut:
    """Objectif en vigueur et historique complet, pour les seuls indicateurs que le compte lit sur ce site."""
    return service.site_objectives(auth, site_id)


@router.post(
    "/sites/{site_id}/objectives", response_model=ObjectiveVersion, status_code=status.HTTP_201_CREATED
)
def create_objective(site_id: uuid.UUID, body: ObjectiveCreate, auth: Manage) -> ObjectiveVersion:
    """Nouvelle version (définition ou retrait), jamais rétroactive ; `expected_version` tranche la course."""
    return service.create(auth, site_id, body)


@router.get("/sites/{site_id}/objectives/evaluation", response_model=EvaluationOut)
def evaluate_objectives(
    site_id: uuid.UUID,
    auth: Read,
    start: Annotated[datetime, Query(alias="from", description="Début de la période (inclus).")],
    end: Annotated[datetime, Query(alias="to", description="Fin de la période (exclue).")],
) -> EvaluationOut:
    """Dit, par indicateur, si un objectif unique couvre toute la période. Aucun écart n'est calculé ici."""
    if start.tzinfo is None or end.tzinfo is None:
        raise AppError("VALIDATION_ERROR", details=[{"field": "from", "type": "timezone_required"}])
    return service.evaluation(auth, site_id, start, end)
