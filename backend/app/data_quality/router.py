"""Rapport de qualité des données (P05-B), en LECTURE SEULE (docs/DATA_QUALITY.md)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.authz.dependencies import Authorized, Require, SettingsDep
from app.authz.routing import SecuredRoute
from app.data_quality import service
from app.data_quality.schemas import QualityReport, QualitySummary
from app.data_quality.summary import summarize

router = APIRouter(tags=["qualité des données"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.quality.read"))]


@router.get("/data-quality/report", response_model=QualityReport)
def read_report(
    auth: Read,
    site_id: uuid.UUID | None = None,
    period_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> QualityReport:
    return service.build_report(auth, site_id=site_id, period_days=period_days)


@router.get("/data-quality/summary", response_model=QualitySummary)
def read_summary(
    auth: Read,
    settings: SettingsDep,
    site_id: uuid.UUID | None = None,
    period_days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> QualitySummary:
    report = service.build_report(auth, site_id=site_id, period_days=period_days)
    # La connexion PostgreSQL est rendue avant l'attente de la passerelle (jusqu'à plusieurs secondes).
    auth.db.rollback()
    return summarize(report, settings)
