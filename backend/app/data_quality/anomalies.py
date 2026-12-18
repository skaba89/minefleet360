"""Anomalies de qualité suivies (FINAL99 P9-08, migration 0114) : ouverture, affectation, cycle, lignage.

Une anomalie est une ligne « à revoir » d'un contrôle (`service.CHECKS`) sur UN site, ouverte explicitement
par un
passage (`scan`). Elle fige son lignage : contrôle, version de règle, tables lues, paramètres appliqués,
période
examinée. Son cycle est un journal en ajout seul (`data_quality_anomaly_event`) dont le dernier événement
donne
l'état : OPEN → IN_PROGRESS → RESOLVED, ou IGNORED avec motif ; RESOLVED et IGNORED sont terminaux.

Droits, à chaque lecture et action : la permission de la route sur le site de l'anomalie ET la permission de
lecture du module de son contrôle sur ce même site. Hors de ces droits, une anomalie est introuvable (404
identique à une anomalie d'une autre société ou inexistante).

Un passage n'ouvre pas deux fois la même donnée : une anomalie encore ouverte, en cours ou mise à l'écart
pour la
même version de règle la couvre. Une anomalie résolue dont la donnée échoue encore est rouverte sous une
nouvelle
anomalie (régression visible).
"""

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Row, bindparam, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.exc import DBAPIError

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.holders import permission_holders
from app.authz.principal import PermissionScope, evaluate
from app.core.errors import AppError
from app.core.http import PageParams
from app.data_quality import history, service, thresholds
from app.data_quality.schemas import (
    AnomalyStatus,
    CheckCode,
    QualityAnomalyAssign,
    QualityAnomalyDetail,
    QualityAnomalyEventOut,
    QualityAnomalyLineage,
    QualityAnomalyOut,
    QualityAnomalyPerson,
    QualityAnomalyScan,
    QualityAnomalyTransition,
    QualityScanItem,
    QualityScanOut,
)
from app.identity.contracts import display_names

logger = logging.getLogger("minefleet.data_quality")

MANAGE = "supervision.quality.manage"
# Borne d'ouverture par contrôle et par passage : au-delà, `truncated` le dit ; un passage suivant continue.
MAX_PER_CHECK = 200
# Une anomalie dans l'un de ces états couvre déjà sa donnée (pour la même version de règle).
COVERING: tuple[str, ...] = ("OPEN", "IN_PROGRESS", "IGNORED")
TERMINAL: frozenset[str] = frozenset({"RESOLVED", "IGNORED"})
_UUIDS = ARRAY(PG_UUID(as_uuid=True))


# --- Visibilité ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Visibility:
    """Couples (contrôle, sites) lisibles : `wide` pour toute la société, sinon une liste de sites."""

    wide: list[str]
    codes: list[str]
    sites: list[uuid.UUID]

    def params(self) -> dict[str, Any]:
        return {"wide": self.wide, "pair_codes": self.codes, "pair_sites": self.sites}


_VISIBLE = (
    "(a.check_code = ANY(CAST(:wide AS text[])) OR EXISTS (SELECT 1 FROM unnest(CAST(:pair_codes AS text[]), "
    ":pair_sites) AS p(code, site) WHERE p.code = a.check_code AND p.site = a.site_id))"
)


def _intersect(route: PermissionScope, module: PermissionScope | None) -> tuple[bool, frozenset[uuid.UUID]]:
    if module is None:
        return False, frozenset()
    if route.tenant_wide and module.tenant_wide:
        return True, frozenset()
    if route.tenant_wide:
        return False, module.site_ids
    if module.tenant_wide:
        return False, route.site_ids
    return False, route.site_ids & module.site_ids


def visibility(auth: Authorized) -> Visibility:
    wide: list[str] = []
    codes: list[str] = []
    sites: list[uuid.UUID] = []
    for check in service.CHECKS:
        everywhere, some = _intersect(auth.scope, evaluate(auth.principal, check.permission))
        if everywhere:
            wide.append(check.code)
        for site in sorted(some):
            codes.append(check.code)
            sites.append(site)
    return Visibility(wide, codes, sites)


def _module_covers(auth: Authorized, code: str, site_id: uuid.UUID) -> bool:
    scope = evaluate(auth.principal, service.BY_CODE[code].permission)
    return scope is not None and scope.covers_site(site_id)


# --- Lecture ------------------------------------------------------------------------------------------

# Dernier événement = état courant.
_FROM = (
    "FROM data_quality_anomaly a JOIN LATERAL (SELECT x.seq, x.status, x.assignee_user_id, x.occurred_at "
    "FROM data_quality_anomaly_event x WHERE x.tenant_id = a.tenant_id "
    "AND x.data_quality_anomaly_id = a.data_quality_anomaly_id ORDER BY x.seq DESC LIMIT 1) e ON true "
)
_SELECT = (
    "SELECT a.data_quality_anomaly_id, a.site_id, a.check_code, a.check_version, a.domain, a.data_source, "
    "a.entity_id, a.reference, a.parameters, a.period_start, a.period_end, a.detected_at, "
    f"e.seq, e.status, e.assignee_user_id, e.occurred_at AS updated_at {_FROM}"
)


def _person(user_id: uuid.UUID | None, names: dict[uuid.UUID, str]) -> QualityAnomalyPerson | None:
    if user_id is None:
        return None
    return QualityAnomalyPerson(user_account_id=user_id, display_name=names.get(user_id))


def _out(row: Row[Any], names: dict[uuid.UUID, str]) -> QualityAnomalyOut:
    check = service.BY_CODE.get(row.check_code)
    return QualityAnomalyOut(
        anomaly_id=row.data_quality_anomaly_id,
        site_id=row.site_id,
        entity_id=row.entity_id,
        reference=row.reference,
        status=row.status,
        assignee=_person(row.assignee_user_id, names),
        version=row.seq,
        detected_at=row.detected_at,
        updated_at=row.updated_at,
        lineage=QualityAnomalyLineage(
            check_code=row.check_code,
            check_version=row.check_version,
            domain=row.domain,
            # Règle courante du code ; la version figée dit si elle a changé depuis la détection.
            rule=check.rule if check is not None and check.version == row.check_version else "",
            data_source=row.data_source,
            parameters=service.applied(row.parameters),
            period_start=row.period_start,
            period_end=row.period_end,
        ),
    )


def _filters(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    statuses: Sequence[AnomalyStatus] | None,
    mine: bool,
) -> tuple[str, dict[str, Any]]:
    history._site_guard(auth, site_id)
    where = (
        f"WHERE a.tenant_id = :tenant AND {_VISIBLE} "
        "AND (CAST(:site AS uuid) IS NULL OR a.site_id = :site) "
        "AND (CAST(:code AS text) IS NULL OR a.check_code = :code) "
        "AND (CAST(:statuses AS text[]) IS NULL OR e.status = ANY(CAST(:statuses AS text[]))) "
        "AND (NOT :mine OR e.assignee_user_id = :me)"
    )
    params = {
        "tenant": auth.tenant_id,
        "site": site_id,
        "code": check_code,
        "statuses": list(statuses) if statuses else None,
        "mine": mine,
        "me": auth.user_id,
        **visibility(auth).params(),
    }
    return where, params


def anomaly_rows(
    auth: Authorized,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    statuses: Sequence[AnomalyStatus] | None,
    mine: bool,
    limit: int,
    offset: int,
) -> tuple[list[QualityAnomalyOut], int]:
    where, params = _filters(auth, site_id=site_id, check_code=check_code, statuses=statuses, mine=mine)
    sites = bindparam("pair_sites", type_=_UUIDS)
    total = auth.db.execute(
        text(f"SELECT count(*) {_FROM}{where}").bindparams(sites),
        params,
    ).scalar_one()
    rows = auth.db.execute(
        text(
            f"{_SELECT}{where} ORDER BY a.detected_at DESC, a.data_quality_anomaly_id LIMIT :limit OFFSET "
            f":offset"
        ).bindparams(sites),
        {**params, "limit": limit, "offset": offset},
    ).all()
    names = display_names(auth.db, {r.assignee_user_id for r in rows if r.assignee_user_id})
    return [_out(row, names) for row in rows], int(total)


def anomaly_page(
    auth: Authorized,
    page: PageParams,
    *,
    site_id: uuid.UUID | None,
    check_code: CheckCode | None,
    statuses: Sequence[AnomalyStatus] | None,
    mine: bool,
) -> tuple[list[QualityAnomalyOut], int]:
    return anomaly_rows(
        auth,
        site_id=site_id,
        check_code=check_code,
        statuses=statuses,
        mine=mine,
        limit=page.page_size,
        offset=page.offset,
    )


def _load(auth: Authorized, anomaly_id: uuid.UUID, *, lock: bool = False) -> Row[Any]:
    """Anomalie visible de l'appelant ; sinon 404, comme une autre société ou un identifiant inconnu."""
    if lock:
        auth.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"data_quality_anomaly:{anomaly_id}"},
        )
    row = auth.db.execute(
        text(f"{_SELECT}WHERE a.tenant_id = :tenant AND a.data_quality_anomaly_id = :id"),
        {"tenant": auth.tenant_id, "id": anomaly_id},
    ).first()
    if (
        row is None
        or not auth.scope.covers_site(row.site_id)
        or not _module_covers(auth, row.check_code, row.site_id)
    ):
        raise AppError("NOT_FOUND")
    return row


def detail(auth: Authorized, anomaly_id: uuid.UUID) -> QualityAnomalyDetail:
    row = _load(auth, anomaly_id)
    events = auth.db.execute(
        text(
            "SELECT seq, event_type, status, assignee_user_id, comment, actor_user_id, occurred_at "
            "FROM data_quality_anomaly_event WHERE tenant_id = :tenant AND data_quality_anomaly_id = :id "
            "ORDER BY seq"
        ),
        {"tenant": auth.tenant_id, "id": anomaly_id},
    ).all()
    people = {e.actor_user_id for e in events} | {e.assignee_user_id for e in events if e.assignee_user_id}
    names = display_names(auth.db, people)
    base = _out(row, names)
    return QualityAnomalyDetail(
        **base.model_dump(),
        events=[
            QualityAnomalyEventOut(
                seq=e.seq,
                event_type=e.event_type,
                status=e.status,
                assignee=_person(e.assignee_user_id, names),
                comment=e.comment,
                actor=QualityAnomalyPerson(
                    user_account_id=e.actor_user_id, display_name=names.get(e.actor_user_id)
                ),
                occurred_at=e.occurred_at,
            )
            for e in events
        ],
    )


# --- Passage : ouverture des anomalies ----------------------------------------------------------------

_INSERT_ANOMALY = text(
    "INSERT INTO data_quality_anomaly (data_quality_anomaly_id, tenant_id, site_id, check_code, "
    "check_version, "
    "domain, data_source, entity_id, reference, parameters, period_start, period_end, detected_at, "
    "detected_by) "
    "VALUES (:id, :tenant, :site, :code, :version, :domain, :source, :entity, :reference, "
    "CAST(:parameters AS jsonb), :start, :now, :now, :actor)"
)
_INSERT_EVENT = text(
    "INSERT INTO data_quality_anomaly_event (tenant_id, data_quality_anomaly_id, seq, event_type, status, "
    "assignee_user_id, comment, actor_user_id, occurred_at) VALUES (:tenant, :id, :seq, :type, :status, "
    ":assignee, :comment, :actor, :at)"
)


def _covered(auth: Authorized, check: service.Check, site_id: uuid.UUID) -> set[uuid.UUID]:
    rows = auth.db.execute(
        text(
            f"{_SELECT}WHERE a.tenant_id = :tenant AND a.site_id = :site AND a.check_code = :code "
            "AND a.check_version = :version AND e.status = ANY(CAST(:covering AS text[]))"
        ),
        {
            "tenant": auth.tenant_id,
            "site": site_id,
            "code": check.code,
            "version": check.version,
            "covering": list(COVERING),
        },
    ).all()
    return {row.entity_id for row in rows}


def scan(auth: Authorized, body: QualityAnomalyScan) -> QualityScanOut:
    history._site_guard(auth, body.site_id)
    site_id = body.site_id
    # Deux passages simultanés sur le même site s'attendent : aucune donnée n'est ouverte deux fois.
    auth.db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"data_quality_scan:{auth.tenant_id}:{site_id}"},
    )
    now = auth.clock.now()
    start = now - timedelta(days=body.period_days)
    effective = thresholds.current(auth.db, auth.tenant_id)
    values = thresholds.bind_values(effective)
    previous = auth.db.execute(text("SELECT current_setting('statement_timeout')")).scalar_one()
    auth.db.execute(
        text("SELECT set_config('statement_timeout', :v, true)"), {"v": f"{history.CHECK_TIMEOUT_MS}ms"}
    )
    items: list[QualityScanItem] = []
    for check in service.CHECKS:
        if not _module_covers(auth, check.code, site_id):
            items.append(
                QualityScanItem(
                    code=check.code,
                    state="NON_AUTORISE",
                    to_review=None,
                    opened=0,
                    already_tracked=0,
                    truncated=False,
                )
            )
            continue
        items.append(_scan_one(auth, check, site_id, start, now, values, effective))
    auth.db.execute(text("SELECT set_config('statement_timeout', :v, true)"), {"v": previous})
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="data_quality.anomaly.scan",
        entity_type="data_quality_anomaly",
        site_id=site_id,
        after={
            "period_days": body.period_days,
            "opened": sum(i.opened for i in items),
            "truncated": [i.code for i in items if i.truncated],
            "failed": [i.code for i in items if i.state == "INDISPONIBLE"],
        },
    )
    auth.db.commit()
    return QualityScanOut(
        site_id=site_id, period_start=start, period_end=now, max_per_check=MAX_PER_CHECK, items=items
    )


def _scan_one(
    auth: Authorized,
    check: service.Check,
    site_id: uuid.UUID,
    start: datetime,
    now: datetime,
    values: dict[str, Any],
    effective: dict[tuple[str, str], thresholds.Effective],
) -> QualityScanItem:
    savepoint = auth.db.begin_nested()
    try:
        rows = service.measure(
            auth.db,
            check,
            tenant_id=auth.tenant_id,
            sites=[site_id],
            start=start,
            now=now,
            examples=MAX_PER_CHECK,
            parameters=values,
        )
        savepoint.commit()
    except DBAPIError as exc:
        savepoint.rollback()
        timeout = getattr(exc.orig, "sqlstate", None) == "57014"
        logger.warning("data_quality_scan_failed", extra={"check": check.code, "timeout": timeout})
        return QualityScanItem(
            code=check.code,
            state="INDISPONIBLE",
            to_review=None,
            opened=0,
            already_tracked=0,
            truncated=False,
        )
    to_review = int(rows[0].to_review)
    failing = [row for row in rows if row.entity_id is not None]
    covered = _covered(auth, check, site_id)
    parameters = history._json(thresholds.snapshot(effective, check.code)) or "{}"
    opened = 0
    for row in failing:
        if row.entity_id in covered:
            continue
        anomaly_id = uuid.uuid4()
        auth.db.execute(
            _INSERT_ANOMALY,
            {
                "id": anomaly_id,
                "tenant": auth.tenant_id,
                "site": site_id,
                "code": check.code,
                "version": check.version,
                "domain": check.domain,
                "source": check.data_source,
                "entity": row.entity_id,
                "reference": row.reference[:200],
                "parameters": parameters,
                "start": start,
                "now": now,
                "actor": auth.user_id,
            },
        )
        auth.db.execute(
            _INSERT_EVENT,
            {
                "tenant": auth.tenant_id,
                "id": anomaly_id,
                "seq": 1,
                "type": "DETECTED",
                "status": "OPEN",
                "assignee": None,
                "comment": None,
                "actor": auth.user_id,
                "at": now,
            },
        )
        opened += 1
    return QualityScanItem(
        code=check.code,
        state="SCANNED",
        to_review=to_review,
        opened=opened,
        already_tracked=len(failing) - opened,
        truncated=to_review > len(failing),
    )


# --- Cycle de vie -------------------------------------------------------------------------------------


def _append(
    auth: Authorized,
    row: Row[Any],
    *,
    event_type: str,
    status: str,
    assignee: uuid.UUID | None,
    comment: str | None,
    action: str,
) -> QualityAnomalyDetail:
    now = max(auth.clock.now(), row.updated_at)
    auth.db.execute(
        _INSERT_EVENT,
        {
            "tenant": auth.tenant_id,
            "id": row.data_quality_anomaly_id,
            "seq": row.seq + 1,
            "type": event_type,
            "status": status,
            "assignee": assignee,
            "comment": comment,
            "actor": auth.user_id,
            "at": now,
        },
    )
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action=action,
        entity_type="data_quality_anomaly",
        entity_id=row.data_quality_anomaly_id,
        site_id=row.site_id,
        reason=comment if event_type == "IGNORED" else None,
        before={"status": row.status, "assignee_user_id": _str(row.assignee_user_id)},
        after={"status": status, "assignee_user_id": _str(assignee), "event": event_type},
        changed_fields=("status",) if status != row.status else ("assignee_user_id",),
    )
    out = detail(auth, row.data_quality_anomaly_id)
    auth.db.commit()
    return out


def _str(value: uuid.UUID | None) -> str | None:
    return None if value is None else str(value)


def _current(auth: Authorized, anomaly_id: uuid.UUID, version: int) -> Row[Any]:
    row = _load(auth, anomaly_id, lock=True)
    if row.seq != version or row.status in TERMINAL:
        raise AppError("CONFLICT", details={"status": row.status, "version": row.seq})
    return row


def transition(
    auth: Authorized, anomaly_id: uuid.UUID, body: QualityAnomalyTransition
) -> QualityAnomalyDetail:
    row = _current(auth, anomaly_id, body.version)
    comment = (body.comment or "").strip() or None
    if body.action == "START":
        if row.status != "OPEN":
            raise AppError("CONFLICT", details={"status": row.status, "version": row.seq})
        # Prendre en charge sans responsable désigné, c'est s'en charger soi-même.
        return _append(
            auth,
            row,
            event_type="STARTED",
            status="IN_PROGRESS",
            assignee=row.assignee_user_id or auth.user_id,
            comment=comment,
            action="data_quality.anomaly.transition",
        )
    if body.action == "IGNORE" and (comment is None or len(comment) < 10):
        raise AppError("VALIDATION_ERROR", details=[{"field": "comment", "type": "missing"}])
    event_type, status = ("RESOLVED", "RESOLVED") if body.action == "RESOLVE" else ("IGNORED", "IGNORED")
    return _append(
        auth,
        row,
        event_type=event_type,
        status=status,
        assignee=row.assignee_user_id,
        comment=comment,
        action="data_quality.anomaly.transition",
    )


def eligible(
    auth: Authorized, check_code: str, site_id: uuid.UUID, ids: set[uuid.UUID] | None = None
) -> list[QualityAnomalyPerson]:
    """Comptes actifs pouvant traiter l'anomalie : droit de traitement ET lecture du module, sur le site."""
    managers = permission_holders(auth, MANAGE, site_id, ids)
    readers = {
        h.user_account_id
        for h in permission_holders(
            auth, service.BY_CODE[check_code].permission, site_id, {m.user_account_id for m in managers}
        )
    }
    return [
        QualityAnomalyPerson(user_account_id=m.user_account_id, display_name=m.display_name)
        for m in managers
        if m.user_account_id in readers
    ]


def assignees(auth: Authorized, anomaly_id: uuid.UUID) -> list[QualityAnomalyPerson]:
    row = _load(auth, anomaly_id)
    return eligible(auth, row.check_code, row.site_id)


def assign(auth: Authorized, anomaly_id: uuid.UUID, body: QualityAnomalyAssign) -> QualityAnomalyDetail:
    row = _current(auth, anomaly_id, body.version)
    if row.assignee_user_id == body.assignee_user_id:
        raise AppError("CONFLICT", details={"status": row.status, "version": row.seq})
    if not eligible(auth, row.check_code, row.site_id, {body.assignee_user_id}):
        raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "assignee_user_id"}])
    return _append(
        auth,
        row,
        event_type="ASSIGNED",
        status=row.status,
        assignee=body.assignee_user_id,
        comment=(body.comment or "").strip() or None,
        action="data_quality.anomaly.assign",
    )
