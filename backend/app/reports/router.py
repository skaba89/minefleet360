"""Rapports périodiques (FINAL99 P9-21) : lecture et export CSV, docs/REPORTS.md.

Les permissions de ces routes n'ouvrent aucune donnée : chaque élément exige la permission de lecture de sa
source sur le site choisi ; chaque rapport, l'un des rôles de son public.
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.audit.contracts import record
from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.reports import export, service
from app.reports.schemas import ReportCode, ReportOut

router = APIRouter(tags=["rapports"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.report.read"))]
Export = Annotated[Authorized, Depends(Require("supervision.report.export"))]
Code = Annotated[ReportCode | None, Query(description="Rapport ; par défaut le premier proposé.")]
Days = Annotated[int, Query(description="Durée de la période : 7, 30 ou 90 jours.")]


@router.get("/reports", response_model=ReportOut)
def read_report(
    auth: Read, report: Code = None, site_id: uuid.UUID | None = None, period_days: Days = 30
) -> ReportOut:
    """Sections du rapport choisi, lues dans les modules d'origine, avec sources, définitions et limites."""
    return service.report(auth, code=report, site_id=site_id, days=period_days)


@router.get(
    "/reports/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "CSV UTF-8 (BOM), séparateur « ; »."}},
)
def export_report(
    auth: Export, report: Code = None, site_id: uuid.UUID | None = None, period_days: Days = 30
) -> Response:
    """Même contenu que la lecture, en CSV ; sans nom ni identifiant de personne ; export journalisé."""
    out = service.report(auth, code=report, site_id=site_id, days=period_days)
    content, rows = export.to_report_csv(out)
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="report.export",
        entity_type="report",
        site_id=site_id,
        after={"report": out.report, "period_days": period_days, "rows": rows, "format": "csv"},
    )
    auth.db.commit()
    stamp = out.generated_at.strftime("%Y%m%d%H%M")
    name = (out.report or "aucun").lower()
    return Response(
        content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="rapport-{name}-{stamp}.csv"',
            "X-Export-Rows": str(rows),
            "Cache-Control": "no-store",
        },
    )
