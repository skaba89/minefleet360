"""Tour de contrôle (P03-A) : signaux ouverts des modules, en LECTURE SEULE (docs/CONTROL_TOWER.md).

La permission de cette route n'ouvre aucune source : chaque source exige en plus la permission de lecture de
son module, sur les sites de cette permission. Le traitement reste dans les modules d'origine.
"""

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.control_tower import service
from app.control_tower.schemas import (
    SignalCategory,
    SignalNature,
    SignalPage,
    SignalSeverity,
    SignalState,
    SiteOverviewPage,
)
from app.core.http import Pagination

router = APIRouter(tags=["tour de contrôle"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.signal.read"))]


@router.get("/control-tower/signals", response_model=SignalPage)
def list_signals(
    auth: Read,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    vehicle_id: uuid.UUID | None = None,
    fleet_number: Annotated[str | None, Query(max_length=40)] = None,
    category: SignalCategory | None = None,
    nature: SignalNature | None = None,
    severity: SignalSeverity | Literal["NONE"] | None = None,
    state: SignalState | None = None,
    responsible_user_id: uuid.UUID | None = None,
    overdue_only: bool = False,
    reminders_only: bool = False,
    occurred_from: AwareDatetime | None = None,
    occurred_to: AwareDatetime | None = None,
) -> SignalPage:
    return service.list_signals(
        auth,
        page,
        service.SignalFilters(
            site_id=site_id,
            vehicle_id=vehicle_id,
            fleet_number=(fleet_number or "").strip() or None,
            category=category,
            nature=nature,
            severity=severity,
            state=state,
            responsible_user_id=responsible_user_id,
            overdue_only=overdue_only,
            reminders_only=reminders_only,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
        ),
    )


@router.get("/control-tower/sites", response_model=SiteOverviewPage)
def list_sites(auth: Read, page: Pagination) -> SiteOverviewPage:
    return service.list_sites(auth, page)
