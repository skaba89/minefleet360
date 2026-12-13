"""Rapport de qualité des données (P05-B), en LECTURE SEULE (docs/DATA_QUALITY.md)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.data_quality import service
from app.data_quality.schemas import QualityReport

router = APIRouter(tags=["qualité des données"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.quality.read"))]


@router.get("/data-quality/report", response_model=QualityReport)
def read_report(
    auth: Read,
    site_id: uuid.UUID | None = None,
    period_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> QualityReport:
    return service.build_report(auth, site_id=site_id, period_days=period_days)
