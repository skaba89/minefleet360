"""Historique de la qualité des données (FINAL99 P7, lot 08) : exécutions figées en ajout seul, sans score.

Une exécution mesure chaque contrôle sur un périmètre unique (un site, ou la société entière pour une
portée société) et n'en garde que les totaux : aucun exemple, aucune référence d'engin, aucune personne.
Chaque contrôle tourne dans son propre point de sauvegarde : une requête en échec ou trop lente donne
INDISPONIBLE sans annuler les autres. Le lecteur ne voit les compteurs d'un contrôle que s'il lit son module
sur le périmètre de l'exécution.

Les contrôles d'une exécution sont mesurés l'un après l'autre (READ COMMITTED) : chacun décrit la base au
moment de sa propre requête.
"""

import json
import logging
import time
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import Row, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.exc import DBAPIError

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, evaluate
from app.core.errors import AppError
from app.core.http import PageParams
from app.core.idempotency import IdempotencyClaim, complete
from app.data_quality import service, thresholds
from app.data_quality.schemas import (
    CheckCode,
    CompareItem,
    CompareOut,
    HistoryResult,
    HistoryRow,
    HistoryState,
    PeriodBounds,
    PeriodSide,
    RunCreate,
    RunOut,
    RunOutcome,
    TrendDirection,
    TrendItem,
    TrendOut,
    TrendPoint,
)

logger = logging.getLogger("minefleet.data_quality")

# Une requête de contrôle plus longue est interrompue : le contrôle est INDISPONIBLE, pas conforme.
CHECK_TIMEOUT_MS = 15_000
# Au-delà de ce temps d'exécution, les contrôles restants ne sont pas lancés (NON_EVALUE).
RUN_BUDGET_SECONDS = 60.0
TREND_MAX_POINTS = 60
MAX_SPAN = timedelta(days=366)
MEASURED: frozenset[HistoryState] = frozenset({"CONFORME", "NON_CONFORME"})
_FAILED: frozenset[HistoryState] = frozenset({"INDISPONIBLE", "NON_EVALUE"})
_UUIDS = ARRAY(PG_UUID(as_uuid=True))


@dataclass(frozen=True)
class Measured:
    check: service.Check
    state: HistoryState
    examined: int | None = None
    anomalies: int | None = None
    error_code: str | None = None


def _json(value: dict[str, Any] | None) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True)


# --- Exécution ----------------------------------------------------------------------------------------


def _check_scope(scope: PermissionScope | None, site_id: uuid.UUID | None) -> bool:
    """Le droit du module couvre-t-il TOUT le périmètre ? Une portée partielle ne mesure pas la société."""
    if scope is None:
        return False
    return scope.tenant_wide if site_id is None else scope.covers_site(site_id)


def _measure_one(
    auth: Authorized,
    check: service.Check,
    site_id: uuid.UUID | None,
    start: datetime,
    now: datetime,
    values: dict[str, Any],
) -> Measured:
    sites = None if site_id is None else [site_id]
    savepoint = auth.db.begin_nested()
    try:
        rows = service.measure(
            auth.db,
            check,
            tenant_id=auth.tenant_id,
            sites=sites,
            start=start,
            now=now,
            examples=0,
            parameters=values,
        )
        savepoint.commit()
    except DBAPIError as exc:
        savepoint.rollback()
        timeout = getattr(exc.orig, "sqlstate", None) == "57014"
        # Le message de la base n'est ni stocké ni renvoyé : seul un code fermé l'est.
        logger.warning("data_quality_check_failed", extra={"check": check.code, "timeout": timeout})
        return Measured(check, "INDISPONIBLE", error_code="TIMEOUT" if timeout else "QUERY_FAILED")
    examined, anomalies = int(rows[0].examined), int(rows[0].to_review)
    if examined == 0:
        return Measured(check, "DONNEES_INSUFFISANTES", 0, 0)
    return Measured(check, "NON_CONFORME" if anomalies else "CONFORME", examined, anomalies)


def _outcome(results: Sequence[Measured]) -> RunOutcome:
    failed = any(r.state in _FAILED for r in results)
    measured = any(r.state not in _FAILED and r.state != "NON_AUTORISE" for r in results)
    if not failed:
        return "COMPLETE"
    return "PARTIAL" if measured else "FAILED"


def _site_guard(auth: Authorized, site_id: uuid.UUID | None) -> None:
    """Site hors portée, d'une autre société ou inconnu : même 404, y compris pour une portée société."""
    if site_id is None:
        return
    known = auth.db.execute(
        text("SELECT 1 FROM site WHERE tenant_id = :tenant AND site_id = :site"),
        {"tenant": auth.tenant_id, "site": site_id},
    ).first()
    if known is None or not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")


def execute(auth: Authorized, body: RunCreate, idempotency_claim: IdempotencyClaim) -> RunOut:
    _site_guard(auth, body.site_id)
    if body.site_id is None and not auth.scope.tenant_wide:
        raise AppError("VALIDATION_ERROR", details=[{"field": "site_id", "type": "missing"}])
    now = auth.clock.now()
    start = now - timedelta(days=body.period_days)
    began = time.monotonic()
    previous = auth.db.execute(text("SELECT current_setting('statement_timeout')")).scalar_one()
    auth.db.execute(text("SELECT set_config('statement_timeout', :v, true)"), {"v": f"{CHECK_TIMEOUT_MS}ms"})
    results: list[Measured] = []
    effective = thresholds.current(auth.db, auth.tenant_id)
    values = thresholds.bind_values(effective)
    for check in service.CHECKS:
        if not _check_scope(evaluate(auth.principal, check.permission), body.site_id):
            results.append(Measured(check, "NON_AUTORISE"))
        elif time.monotonic() - began > RUN_BUDGET_SECONDS:
            results.append(Measured(check, "NON_EVALUE"))
        else:
            results.append(_measure_one(auth, check, body.site_id, start, now, values))
    auth.db.execute(text("SELECT set_config('statement_timeout', :v, true)"), {"v": previous})
    outcome = _outcome(results)
    finished = max(auth.clock.now(), now)
    run_id = uuid.uuid4()
    auth.db.execute(
        text(
            "INSERT INTO data_quality_run (data_quality_run_id, tenant_id, site_id, period_days, "
            "period_start, period_end, trigger_source, outcome, requested_by, started_at, finished_at) "
            "VALUES (:run, :tenant, :site, :days, :start, :now, 'API', :outcome, :actor, :now, :finished)"
        ),
        {
            "run": run_id,
            "tenant": auth.tenant_id,
            "site": body.site_id,
            "days": body.period_days,
            "start": start,
            "now": now,
            "outcome": outcome,
            "actor": auth.user_id,
            "finished": finished,
        },
    )
    auth.db.execute(
        text(
            "INSERT INTO data_quality_result (tenant_id, data_quality_run_id, check_code, check_version, "
            "domain, period_bound, data_source, state, examined, anomalies, error_code, parameters) VALUES "
            "(:tenant, :run, :code, :version, :domain, :bound, :source, :state, :examined, :anomalies, "
            ":error, "
            "CAST(:parameters AS jsonb))"
        ),
        [
            {
                "tenant": auth.tenant_id,
                "run": run_id,
                "code": r.check.code,
                "version": r.check.version,
                "domain": r.check.domain,
                "bound": r.check.period_bound,
                "source": r.check.data_source,
                "state": r.state,
                "examined": r.examined,
                "anomalies": r.anomalies,
                "error": r.error_code,
                "parameters": _json(thresholds.snapshot(effective, r.check.code)),
            }
            for r in results
        ],
    )
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="data_quality.run",
        entity_type="data_quality_run",
        entity_id=run_id,
        site_id=body.site_id,
        after={"outcome": outcome, "period_days": body.period_days},
    )
    complete(
        auth.db,
        idempotency_claim,
        response_status=201,
        resource_type="data_quality_run",
        resource_id=run_id,
        completed_at=now,
    )
    out = run_out(auth, run_id)
    auth.db.commit()
    return out


# --- Lecture ------------------------------------------------------------------------------------------


def _readable_checks(auth: Authorized, site_id: uuid.UUID | None) -> set[CheckCode]:
    return {c.code for c in service.CHECKS if _check_scope(evaluate(auth.principal, c.permission), site_id)}


def _visibility(auth: Authorized) -> dict[str, Any]:
    """Exécutions lisibles : celles d'un site de la portée ; celles de la société pour une portée société."""
    return {"all": auth.scope.tenant_wide, "sites": sorted(auth.scope.site_ids)}


_VISIBLE = "(:all OR r.site_id = ANY(:sites))"
_COLUMNS = (
    "r.data_quality_run_id, r.site_id, r.period_days, r.period_start, r.period_end, r.outcome, "
    "x.check_code, x.check_version, x.domain, x.period_bound, x.data_source, x.state, x.examined, "
    "x.anomalies, x.error_code, x.parameters"
)
_FROM = (
    "FROM data_quality_result x JOIN data_quality_run r ON r.tenant_id = x.tenant_id "
    "AND r.data_quality_run_id = x.data_quality_run_id"
)


def _result(row: Row[Any], readable: bool) -> dict[str, Any]:
    hidden = not readable
    return {
        "code": row.check_code,
        "version": row.check_version,
        "domain": row.domain,
        "period_bound": row.period_bound,
        "data_source": row.data_source,
        "state": "NON_AUTORISE" if hidden else row.state,
        "examined": None if hidden else row.examined,
        "anomalies": None if hidden else row.anomalies,
        "error_code": None if hidden else row.error_code,
        "masked": hidden and row.state != "NON_AUTORISE",
        "parameters": service.applied(row.parameters),
    }


def _history_row(row: Row[Any], readable: bool) -> HistoryRow:
    return HistoryRow(
        **_result(row, readable),
        run_id=row.data_quality_run_id,
        site_id=row.site_id,
        period_days=row.period_days,
        period_start=row.period_start,
        executed_at=row.period_end,
        outcome=row.outcome,
    )


def _order() -> list[str]:
    return [c.code for c in service.CHECKS]


def run_out(auth: Authorized, run_id: uuid.UUID) -> RunOut:
    """Exécution visible du lecteur ; 404 identique pour un autre site, une autre société ou un inconnu."""
    rows = auth.db.execute(
        text(
            f"SELECT {_COLUMNS}, r.trigger_source, r.started_at, r.finished_at {_FROM} "
            f"WHERE r.tenant_id = :tenant AND r.data_quality_run_id = :run AND {_VISIBLE} "
            "ORDER BY array_position(CAST(:order AS text[]), x.check_code)"
        ).bindparams(bindparam("sites", type_=_UUIDS)),
        {"tenant": auth.tenant_id, "run": run_id, "order": _order(), **_visibility(auth)},
    ).all()
    if not rows:
        raise AppError("NOT_FOUND")
    first = rows[0]
    readable = _readable_checks(auth, first.site_id)
    return RunOut(
        run_id=first.data_quality_run_id,
        site_id=first.site_id,
        period_days=first.period_days,
        period_start=first.period_start,
        period_end=first.period_end,
        trigger_source=first.trigger_source,
        outcome=first.outcome,
        started_at=first.started_at,
        finished_at=first.finished_at,
        results=[HistoryResult(**_result(row, row.check_code in readable)) for row in rows],
    )


def _span(start: datetime, end: datetime, field: str) -> None:
    if not start < end or end - start > MAX_SPAN:
        raise AppError("VALIDATION_ERROR", details=[{"field": field, "type": "range"}])


def _filters(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    executed_from: datetime | None,
    executed_to: datetime | None,
) -> tuple[str, dict[str, Any]]:
    _site_guard(auth, site_id)
    if executed_from is not None and executed_to is not None and executed_from >= executed_to:
        raise AppError("VALIDATION_ERROR", details=[{"field": "executed_to", "type": "range"}])
    where = (
        f"WHERE r.tenant_id = :tenant AND {_VISIBLE} AND (CAST(:site AS uuid) IS NULL OR r.site_id = :site) "
        "AND (CAST(:code AS text) IS NULL OR x.check_code = :code) "
        "AND (CAST(:from AS timestamptz) IS NULL OR r.period_end >= :from) "
        "AND (CAST(:to AS timestamptz) IS NULL OR r.period_end < :to)"
    )
    params = {
        "tenant": auth.tenant_id,
        "site": site_id,
        "code": check_code,
        "from": executed_from,
        "to": executed_to,
        **_visibility(auth),
    }
    return where, params


def history_rows(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    executed_from: datetime | None,
    executed_to: datetime | None,
    limit: int,
    offset: int,
) -> tuple[list[HistoryRow], int]:
    where, params = _filters(
        auth, site_id=site_id, check_code=check_code, executed_from=executed_from, executed_to=executed_to
    )
    sites = bindparam("sites", type_=_UUIDS)
    total = auth.db.execute(
        text(f"SELECT count(*) {_FROM} {where}").bindparams(sites),
        params,
    ).scalar_one()
    rows = auth.db.execute(
        text(
            f"SELECT {_COLUMNS} {_FROM} {where} "
            "ORDER BY r.period_end DESC, r.data_quality_run_id, "
            "array_position(CAST(:order AS text[]), x.check_code) LIMIT :limit OFFSET :offset"
        ).bindparams(sites),
        {**params, "order": _order(), "limit": limit, "offset": offset},
    ).all()
    readable = {site: _readable_checks(auth, site) for site in {row.site_id for row in rows}}
    return [_history_row(row, row.check_code in readable[row.site_id]) for row in rows], int(total)


def history_page(
    auth: Authorized,
    page: PageParams,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    executed_from: datetime | None,
    executed_to: datetime | None,
) -> tuple[list[HistoryRow], int]:
    return history_rows(
        auth,
        site_id=site_id,
        check_code=check_code,
        executed_from=executed_from,
        executed_to=executed_to,
        limit=page.page_size,
        offset=page.offset,
    )


# Périmètre fixe pour comparer et suivre : un site donné, sinon les exécutions sur la société entière.
_PERIMETER = (
    f"r.tenant_id = :tenant AND {_VISIBLE} AND "
    "((CAST(:site AS uuid) IS NULL AND r.site_id IS NULL) OR r.site_id = :site)"
)


def _side(auth: Authorized, site_id: uuid.UUID | None, start: datetime, end: datetime) -> dict[str, Any]:
    params = {"tenant": auth.tenant_id, "site": site_id, "start": start, "end": end, **_visibility(auth)}
    sites = bindparam("sites", type_=_UUIDS)
    window = f"{_FROM} WHERE {_PERIMETER} AND r.period_end >= :start AND r.period_end < :end"
    counts = auth.db.execute(
        text(f"SELECT x.check_code, x.state, count(*) AS n {window} GROUP BY 1, 2").bindparams(sites),
        params,
    ).all()
    last = auth.db.execute(
        text(
            f"SELECT DISTINCT ON (x.check_code) {_COLUMNS} {window} "
            "ORDER BY x.check_code, r.period_end DESC, r.data_quality_run_id DESC"
        ).bindparams(sites),
        params,
    ).all()
    states: dict[str, Counter[str]] = {}
    for row in counts:
        states.setdefault(row.check_code, Counter())[row.state] = int(row.n)
    return {"states": states, "last": {row.check_code: row for row in last}}


def compare(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    a_start: datetime | None,
    a_end: datetime | None,
    b_start: datetime | None,
    b_end: datetime | None,
) -> CompareOut:
    _site_guard(auth, site_id)
    now = auth.clock.now()
    b_end = b_end or now
    b_start = b_start or b_end - timedelta(days=30)
    a_end = a_end or b_start
    a_start = a_start or a_end - (b_end - b_start)
    _span(a_start, a_end, "a_end")
    _span(b_start, b_end, "b_end")
    readable = _readable_checks(auth, site_id)
    sides = [_side(auth, site_id, a_start, a_end), _side(auth, site_id, b_start, b_end)]
    items: list[CompareItem] = []
    for code in _order():
        ok = code in readable
        built: list[PeriodSide] = []
        for side in sides:
            counter = side["states"].get(code, Counter()) if ok else Counter()
            row = side["last"].get(code)
            built.append(
                PeriodSide(
                    runs=sum(counter.values()) if ok else 0,
                    states=cast(dict[HistoryState, int], dict(counter)),
                    last=_history_row(row, True) if ok and row is not None else None,
                )
            )
        a_last, b_last = built[0].last, built[1].last
        change = (
            b_last.anomalies - a_last.anomalies  # type: ignore[operator]
            if a_last is not None
            and b_last is not None
            and a_last.state in MEASURED
            and b_last.state in MEASURED
            else None
        )
        items.append(CompareItem(code=code, masked=not ok, a=built[0], b=built[1], anomalies_change=change))
    return CompareOut(
        site_id=site_id,
        a=PeriodBounds(start=a_start, end=a_end),
        b=PeriodBounds(start=b_start, end=b_end),
        items=items,
    )


def direction(points: Sequence[TrendPoint]) -> tuple[int, TrendDirection]:
    """Premier et dernier résultat MESURÉ ; rien à examiner ou indisponible n'entre pas dans la tendance."""
    measured = [p for p in points if p.state in MEASURED and p.anomalies is not None]
    if len(measured) < 2:
        return len(measured), "INDETERMINE"
    first, last = measured[0].anomalies, measured[-1].anomalies
    assert first is not None and last is not None
    return len(measured), "HAUSSE" if last > first else "BAISSE" if last < first else "STABLE"


def trend(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    start: datetime | None,
    end: datetime | None,
) -> TrendOut:
    _site_guard(auth, site_id)
    end = end or auth.clock.now()
    start = start or end - timedelta(days=90)
    _span(start, end, "end")
    readable = _readable_checks(auth, site_id)
    rows = auth.db.execute(
        text(
            "SELECT * FROM (SELECT x.check_code, x.state, x.examined, x.anomalies, "  # noqa: S608
            "r.data_quality_run_id, r.period_end, row_number() OVER (PARTITION BY x.check_code "
            f"ORDER BY r.period_end DESC, r.data_quality_run_id DESC) AS rank {_FROM} WHERE {_PERIMETER} "
            "AND r.period_end >= :start AND r.period_end < :end "
            "AND (CAST(:code AS text) IS NULL OR x.check_code = :code)) ranked WHERE rank <= :n "
            "ORDER BY period_end, data_quality_run_id"
        ).bindparams(bindparam("sites", type_=_UUIDS)),
        {
            "tenant": auth.tenant_id,
            "site": site_id,
            "code": check_code,
            "start": start,
            "end": end,
            "n": TREND_MAX_POINTS,
            **_visibility(auth),
        },
    ).all()
    items: list[TrendItem] = []
    for code in _order():
        if check_code is not None and code != check_code:
            continue
        ok = code in readable
        points = [
            TrendPoint(
                run_id=row.data_quality_run_id,
                executed_at=row.period_end,
                state=row.state,
                examined=row.examined,
                anomalies=row.anomalies,
            )
            for row in rows
            if ok and row.check_code == code
        ]
        measured, way = direction(points)
        items.append(
            TrendItem(code=code, masked=not ok, points=points, measured_points=measured, direction=way)
        )
    return TrendOut(site_id=site_id, start=start, end=end, max_points=TREND_MAX_POINTS, items=items)
