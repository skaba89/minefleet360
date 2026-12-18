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
from app.data_quality import anomalies, export, history, service, thresholds
from app.data_quality.schemas import (
    AnomalyStatus,
    CheckCode,
    CompareOut,
    HistoryRow,
    QualityAnomalyAssign,
    QualityAnomalyAssignees,
    QualityAnomalyDetail,
    QualityAnomalyOut,
    QualityAnomalyScan,
    QualityAnomalyTransition,
    QualityReport,
    QualityScanOut,
    QualitySummary,
    QualityThresholdList,
    QualityThresholdOut,
    QualityThresholdSet,
    RunCreate,
    RunOut,
    TrendOut,
)
from app.data_quality.summary import summarize

router = APIRouter(tags=["qualité des données"], route_class=SecuredRoute)
Read = Annotated[Authorized, Depends(Require("supervision.quality.read"))]
Run = Annotated[Authorized, Depends(Require("supervision.quality.run"))]
Export = Annotated[Authorized, Depends(Require("supervision.quality.export"))]
Manage = Annotated[Authorized, Depends(Require(anomalies.MANAGE))]
Configure = Annotated[Authorized, Depends(Require("supervision.quality.configure"))]
Statuses = Annotated[list[AnomalyStatus] | None, Query(alias="status", description="États (répétable).")]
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


# --- Seuils et anomalies suivies (FINAL99 P9-08) -------------------------------------------------------


@router.get("/data-quality/thresholds", response_model=QualityThresholdList)
def read_thresholds(auth: Read) -> QualityThresholdList:
    """Paramètres appliqués ; `VALEUR_DE_TRAVAIL` : défaut du code, non validé par un exploitant."""
    return QualityThresholdList(items=thresholds.list_thresholds(auth))


@router.post(
    "/data-quality/thresholds", response_model=QualityThresholdOut, status_code=status.HTTP_201_CREATED
)
def set_threshold(body: QualityThresholdSet, auth: Configure) -> QualityThresholdOut:
    """Nouvelle valeur pour la société (ajout seul, motivée, journalisée).

    `value: null` rend la valeur de travail.
    """
    return thresholds.set_threshold(auth, body)


@router.post("/data-quality/anomalies/scan", response_model=QualityScanOut)
def scan_anomalies(body: QualityAnomalyScan, auth: Manage) -> QualityScanOut:
    """Ouvre une anomalie par ligne à revoir non encore suivie, sur un site, pour les contrôles lisibles."""
    return anomalies.scan(auth, body)


@router.get("/data-quality/anomalies", response_model=Page[QualityAnomalyOut])
def list_anomalies(
    auth: Read,
    page: Pagination,
    site_id: uuid.UUID | None = None,
    check_code: CheckCode | None = None,
    statuses: Statuses = None,
    mine: bool = False,
) -> Page[QualityAnomalyOut]:
    items, total = anomalies.anomaly_page(
        auth, page, site_id=site_id, check_code=check_code, statuses=statuses, mine=mine
    )
    return Page(items=items, page=page.page, page_size=page.page_size, total=total)


@router.get(
    "/data-quality/anomalies/export",
    response_class=Response,
    responses={200: {"content": {"text/csv": {}}, "description": "CSV UTF-8 (BOM), séparateur « ; »."}},
)
def export_anomalies(
    auth: Export,
    site_id: uuid.UUID | None = None,
    check_code: CheckCode | None = None,
    statuses: Statuses = None,
) -> Response:
    """Export journalisé, borné à 5 000 lignes, sans nom de personne : `X-Export-Truncated` le signale."""
    content, rows, truncated = export.export_anomalies(
        auth, site_id=site_id, check_code=check_code, statuses=statuses
    )
    auth.db.commit()
    stamp = auth.clock.now().strftime("%Y%m%d%H%M")
    return Response(
        content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="qualite-donnees-anomalies-{stamp}.csv"',
            "X-Export-Rows": str(rows),
            "X-Export-Truncated": "true" if truncated else "false",
            "Cache-Control": "no-store",
        },
    )


@router.get("/data-quality/anomalies/{data_quality_anomaly_id}", response_model=QualityAnomalyDetail)
def read_anomaly(data_quality_anomaly_id: uuid.UUID, auth: Read) -> QualityAnomalyDetail:
    return anomalies.detail(auth, data_quality_anomaly_id)


@router.get(
    "/data-quality/anomalies/{data_quality_anomaly_id}/assignees", response_model=QualityAnomalyAssignees
)
def anomaly_assignees(data_quality_anomaly_id: uuid.UUID, auth: Manage) -> QualityAnomalyAssignees:
    """Comptes pouvant traiter l'anomalie : droit de traitement et lecture du module, sur son site."""
    return QualityAnomalyAssignees(items=anomalies.assignees(auth, data_quality_anomaly_id))


@router.post(
    "/data-quality/anomalies/{data_quality_anomaly_id}/transitions",
    response_model=QualityAnomalyDetail,
    status_code=status.HTTP_201_CREATED,
)
def transition_anomaly(
    data_quality_anomaly_id: uuid.UUID, body: QualityAnomalyTransition, auth: Manage
) -> QualityAnomalyDetail:
    """START, RESOLVE ou IGNORE (motif obligatoire) ; `version` périmée ou anomalie close : 409."""
    return anomalies.transition(auth, data_quality_anomaly_id, body)


@router.post(
    "/data-quality/anomalies/{data_quality_anomaly_id}/assignments",
    response_model=QualityAnomalyDetail,
    status_code=status.HTTP_201_CREATED,
)
def assign_anomaly(
    data_quality_anomaly_id: uuid.UUID, body: QualityAnomalyAssign, auth: Manage
) -> QualityAnomalyDetail:
    return anomalies.assign(auth, data_quality_anomaly_id, body)
