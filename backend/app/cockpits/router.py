"""Cockpits de direction par rôle (FINAL99 P9-23) : lecture seule, docs/COCKPITS.md.

La permission de cette route n'ouvre aucune donnée : chaque carte exige la permission de lecture de sa source,
sur le site choisi ; chaque cockpit, l'un des rôles de son public.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.cockpits import service
from app.cockpits.schemas import CockpitCode, CockpitOut

router = APIRouter(tags=["cockpits"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.cockpit.read"))]


@router.get("/cockpits", response_model=CockpitOut)
def read_cockpit(
    auth: Read,
    cockpit: Annotated[
        CockpitCode | None, Query(description="Cockpit ; par défaut le premier proposé.")
    ] = None,
    site_id: uuid.UUID | None = None,
    period_days: Annotated[int, Query(description="Durée de la période : 7, 30 ou 90 jours.")] = 30,
) -> CockpitOut:
    """Cartes du cockpit choisi, lues dans les modules d'origine, avec source et définition de chacune."""
    return service.cockpit(auth, code=cockpit, site_id=site_id, days=period_days)
