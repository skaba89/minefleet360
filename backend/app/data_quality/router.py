"""Rapport de qualité des données (P05-B) et historique (FINAL99 P7, lots 08-09) : docs/DATA_QUALITY.md."""

import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response, status

from app.authz.dependencies import Authorized, Require, SettingsDep
from app.authz.routing import SecuredRoute
from app.core.errors import AppError
from app.core.http import Page, Pagination
from app.core.idempotency import claim, validate_idempotency_key
from app.data_quality import export, history, service
from app.data_quality.schemas import (
    CheckCode,
    CompareOut,
    HistoryRow,
    QualityReport,
    QualitySummary,
    RunCreate,
    RunOut,
    TrendOut,
)
from app.data_quality.summary import summarize

router = APIRouter(tags=["qualité des données"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.quality.read"))]
Run = Annotated[Authorized, Depends(Require("supervision.quality.run"))]
Export = Annotated[Authorized, Depends(Require("supervision.quality.export"))]
Executed = Annotated[datetime | None, Query(description="Exécutions à partir de cette date (incluse).")]
ExecutedTo = Annotated[datetime | None, Query(description="Exécutions avant cette date (exclue).")]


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


@router.post("/data-quality/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
def create_run(
    body: RunCreate,
    auth: Run,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> RunOut:
    """Exécute les contrôles et fige leurs totaux. Clé obligatoire : un rejeu renvoie la même exécution."""
    payload = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode("utf-8")
    owned = claim(
        auth.db,
        tenant_id=auth.tenant_id,
        user_account_id=auth.user_id,
        key=validate_idempotency_key(idempotency_key),
        method="POST",
        path="/data-quality/runs",
        body=payload,
        now=auth.clock.now(),
    )
    if owned.replay is not None:
        if owned.replay.resource_type != "data_quality_run":
            raise AppError("IDEMPOTENCY_KEY_REUSED")
        response.headers["Idempotency-Replayed"] = "true"
        return history.run_out(auth, owned.replay.resource_id)
    return history.execute(auth, body, owned)


@router.get("/data-quality/history", response_model=Page[HistoryRow])
def read_history(
    auth: Read,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    check_code: CheckCode | None = None,
    executed_from: Executed = None,
    executed_to: ExecutedTo = None,
) -> Page[HistoryRow]:
    items, total = history.history_page(
        auth,
        page,
        site_id=site_id,
        check_code=check_code,
        executed_from=executed_from,
        executed_to=executed_to,
    )
    return Page(items=items, page=page.page, page_size=page.page_size, total=total)


@router.get("/data-quality/history/compare", response_model=CompareOut)
def compare_history(
    auth: Read,
    site_id: uuid.UUID | None = None,
    a_start: datetime | None = None,
    a_end: datetime | None = None,
    b_start: datetime | None = None,
    b_end: datetime | None = None,
) -> CompareOut:
    """Période B (par défaut 30 derniers jours) comparée à A (par défaut même durée, juste avant B)."""
    return history.compare(auth, site_id=site_id, a_start=a_start, a_end=a_end, b_start=b_start, b_end=b_end)


@router.get("/data-quality/history/trend", response_model=TrendOut)
def trend_history(
    auth: Read,
    site_id: uuid.UUID | None = None,
    check_code: CheckCode | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> TrendOut:
    return history.trend(auth, site_id=site_id, check_code=check_code, start=start, end=end)


@router.get(
    "/data-quality/history/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "CSV UTF-8 (BOM), séparateur « ; »."}},
)
def export_history(
    auth: Export,
    site_id: uuid.UUID | None = None,
    check_code: CheckCode | None = None,
    executed_from: Executed = None,
    executed_to: ExecutedTo = None,
) -> Response:
    """Export journalisé, borné à 5 000 lignes : `X-Export-Truncated` le signale."""
    content, rows, truncated = export.export(
        auth, site_id=site_id, check_code=check_code, executed_from=executed_from, executed_to=executed_to
    )
    auth.db.commit()
    stamp = auth.clock.now().strftime("%Y%m%d%H%M")
    return Response(
        content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="qualite-donnees-historique-{stamp}.csv"',
            "X-Export-Rows": str(rows),
            "X-Export-Truncated": "true" if truncated else "false",
            "Cache-Control": "no-store",
        },
    )
