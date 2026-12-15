"""Objectifs par site et par indicateur (FINAL99 P7, lot 17), docs/OBJECTIFS_SITES.md.

Règles :
- aucun objectif par défaut : un indicateur sans saisie est « objectif non défini » ;
- chaque saisie est une nouvelle version (ajout seul) ; la version la plus récente dont la date d'effet est
  atteinte fait foi. Une date d'effet n'est jamais passée : l'objectif en vigueur à un instant passé ne
  change plus ;
- l'unité est celle de la définition de l'indicateur (docs/INDICATORS.md) ; le coût porte la devise saisie ;
- un objectif n'est lu (et saisi) que par un compte qui lit déjà l'indicateur sur ce site : la productivité
  exige aussi `dispatch.indicators.read`, comme son tonnage ;
- aucun écart ni jugement n'est calculé ici : l'évaluation dit seulement si un objectif unique couvre la
  période.
"""

import re
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, cast

from sqlalchemy import Row, text
from sqlalchemy.exc import IntegrityError

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.authz.principal import evaluate
from app.core.errors import AppError, map_integrity_error
from app.identity.contracts import display_names
from app.site_objectives.schemas import (
    EvaluationOut,
    EvaluationStatus,
    IndicatorCode,
    IndicatorEvaluation,
    IndicatorObjectives,
    ObjectiveCreate,
    ObjectiveVersion,
    SiteObjectivesOut,
)

MANAGE = "site.objective.manage"
MAX_SPAN = timedelta(days=366)
# La fin de période est exclue : l'objectif « en vigueur à la fin » est lu juste avant.
_INSTANT = timedelta(microseconds=1)
_RELIABILITY = "maintenance.reliability.read"
_DISPATCH = "dispatch.indicators.read"
_CURRENCY = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True)
class Indicator:
    code: IndicatorCode
    label: str
    # None : devise saisie (coût). Sinon l'unité de docs/INDICATORS.md, la même que le tableau de bord.
    unit: str | None
    # Un total (litres, coût) dépend de la durée de la période : l'objectif porte une durée de référence.
    period_bound: bool
    # Toutes exigées sur le site : on ne lit l'objectif que si l'on lit l'indicateur.
    permissions: tuple[str, ...]
    max_value: Decimal | None = None


INDICATORS: tuple[Indicator, ...] = (
    Indicator("TECHNICAL_AVAILABILITY", "Disponibilité technique", "%", False, (_RELIABILITY,), Decimal(100)),
    Indicator("MTBF", "Temps moyen entre pannes", "h", False, (_RELIABILITY,)),
    Indicator("MTTR", "Délai de remise en service", "h", False, (_RELIABILITY,)),
    Indicator("UTILIZATION", "Utilisation des engins", "%", False, (_RELIABILITY,), Decimal(100)),
    Indicator("PRODUCTIVITY", "Productivité", "t/h", False, (_RELIABILITY, _DISPATCH)),
    Indicator("CYCLE_TIME", "Temps de rotation", "min", False, (_DISPATCH,)),
    Indicator("FUEL_DISTRIBUTED", "Carburant distribué", "L", True, ("fuel.stock.read",)),
    Indicator("OPERATING_COST", "Coût d'exploitation", None, True, ("cost.vehicle.read",)),
)
BY_CODE: dict[str, Indicator] = {i.code: i for i in INDICATORS}

_SELECT = (
    "SELECT site_objective_id, site_id, indicator, version, action, target_value, unit, direction, "
    "period_days, valid_from, valid_until, reason, created_by, created_at FROM site_objective "
)


# --- Autorisations ------------------------------------------------------------------------------------


def _covers(auth: Authorized, permission: str, site_id: uuid.UUID) -> bool:
    scope = evaluate(auth.principal, permission)
    return scope is not None and scope.covers_site(site_id)


def readable(auth: Authorized, indicator: Indicator, site_id: uuid.UUID) -> bool:
    return all(_covers(auth, p, site_id) for p in indicator.permissions)


def manageable(auth: Authorized, indicator: Indicator, site_id: uuid.UUID) -> bool:
    return readable(auth, indicator, site_id) and _covers(auth, MANAGE, site_id)


def _site_guard(auth: Authorized, site_id: uuid.UUID) -> None:
    """Site inconnu, d'une autre société ou hors de la portée de la route : même 404."""
    known = auth.db.execute(
        text("SELECT 1 FROM site WHERE tenant_id = :tenant AND site_id = :site"),
        {"tenant": auth.tenant_id, "site": site_id},
    ).first()
    if known is None or not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")


# --- Chronologie --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Entry:
    """Une version, telle que stockée. Seuls les champs utiles à la chronologie sont typés ici."""

    site_objective_id: uuid.UUID
    version: int
    action: str
    valid_from: datetime
    valid_until: datetime | None


def effective(entries: Sequence[Entry], at: datetime) -> Entry | None:
    """Version en vigueur à `at` : la plus récente des versions effectives ; None si retirée ou expirée."""
    started = [e for e in entries if e.valid_from <= at]
    if not started:
        return None
    latest = max(started, key=lambda e: e.version)
    if latest.action == "WITHDRAW" or (latest.valid_until is not None and at >= latest.valid_until):
        return None
    return latest


def status_over(
    entries: Sequence[Entry], start: datetime, end: datetime
) -> tuple[EvaluationStatus, Entry | None]:
    """État sur [start, end) : un seul objectif inchangé, aucun, ou un changement en cours de période."""
    instants = {start}
    for e in entries:
        for bound in (e.valid_from, e.valid_until):
            if bound is not None and start < bound < end:
                instants.add(bound)
    states = {effective(entries, at) for at in instants}
    if len(states) > 1:
        return "CHANGED_DURING_PERIOD", None
    only = states.pop()
    return ("NOT_DEFINED", None) if only is None else ("DEFINED", only)


# --- Lecture ------------------------------------------------------------------------------------------


def _rows(auth: Authorized, site_id: uuid.UUID) -> list[Row[Any]]:
    return list(
        auth.db.execute(
            text(_SELECT + "WHERE tenant_id = :tenant AND site_id = :site ORDER BY indicator, version DESC"),
            {"tenant": auth.tenant_id, "site": site_id},
        )
    )


def _entry(row: Row[Any]) -> Entry:
    return Entry(row.site_objective_id, row.version, row.action, row.valid_from, row.valid_until)


def _version(row: Row[Any], names: dict[uuid.UUID, str]) -> ObjectiveVersion:
    return ObjectiveVersion(
        site_objective_id=row.site_objective_id,
        site_id=row.site_id,
        indicator=row.indicator,
        version=row.version,
        action=row.action,
        target_value=row.target_value,
        unit=row.unit,
        direction=row.direction,
        period_days=row.period_days,
        valid_from=row.valid_from,
        valid_until=row.valid_until,
        reason=row.reason,
        created_by=row.created_by,
        created_by_name=names.get(row.created_by),
        created_at=row.created_at,
    )


def _by_indicator(rows: Iterable[Row[Any]]) -> dict[str, list[Row[Any]]]:
    grouped: dict[str, list[Row[Any]]] = {}
    for row in rows:
        grouped.setdefault(row.indicator, []).append(row)
    return grouped


def site_objectives(auth: Authorized, site_id: uuid.UUID) -> SiteObjectivesOut:
    _site_guard(auth, site_id)
    now = auth.clock.now()
    visible = [i for i in INDICATORS if readable(auth, i, site_id)]
    grouped = _by_indicator(r for r in _rows(auth, site_id) if r.indicator in {i.code for i in visible})
    names = display_names(auth.db, {r.created_by for rows in grouped.values() for r in rows})
    out = []
    for indicator in visible:
        rows = grouped.get(indicator.code, [])
        current = effective([_entry(r) for r in rows], now)
        row_of = {r.site_objective_id: r for r in rows}
        out.append(
            IndicatorObjectives(
                indicator=indicator.code,
                label=indicator.label,
                unit=indicator.unit,
                period_bound=indicator.period_bound,
                can_manage=manageable(auth, indicator, site_id),
                latest_version=rows[0].version if rows else 0,
                current=None if current is None else _version(row_of[current.site_objective_id], names),
                history=[_version(r, names) for r in rows],
            )
        )
    return SiteObjectivesOut(site_id=site_id, generated_at=now, indicators=out)


def evaluation(auth: Authorized, site_id: uuid.UUID, start: datetime, end: datetime) -> EvaluationOut:
    if start >= end or end - start > MAX_SPAN:
        raise AppError("VALIDATION_ERROR", details=[{"field": "to", "type": "period_invalid"}])
    _site_guard(auth, site_id)
    visible = [i for i in INDICATORS if readable(auth, i, site_id)]
    grouped = _by_indicator(r for r in _rows(auth, site_id) if r.indicator in {i.code for i in visible})
    names = display_names(auth.db, {r.created_by for rows in grouped.values() for r in rows})
    out = []
    for indicator in visible:
        rows = grouped.get(indicator.code, [])
        entries = [_entry(r) for r in rows]
        status, only = status_over(entries, start, end)
        last = effective(entries, end - _INSTANT)
        row_of = {r.site_objective_id: r for r in rows}
        out.append(
            IndicatorEvaluation(
                indicator=indicator.code,
                status=status,
                objective=None if only is None else _version(row_of[only.site_objective_id], names),
                in_force_at_end=None if last is None else _version(row_of[last.site_objective_id], names),
            )
        )
    return EvaluationOut(site_id=site_id, period_start=start, period_end=end, indicators=out)


# --- Saisie -------------------------------------------------------------------------------------------


def _invalid(field: str, kind: str) -> AppError:
    return AppError("VALIDATION_ERROR", details=[{"field": field, "type": kind}])


def _check_definition(indicator: Indicator, body: ObjectiveCreate) -> None:
    if body.action == "WITHDRAW":
        filled = [
            name
            for name in ("target_value", "unit", "direction", "period_days", "valid_until")
            if getattr(body, name) is not None
        ]
        if filled:
            raise _invalid(filled[0], "not_allowed_on_withdraw")
        return
    for name in ("target_value", "unit", "direction"):
        if getattr(body, name) is None:
            raise _invalid(name, "missing")
    unit = cast(str, body.unit)
    if indicator.unit is None:
        if not _CURRENCY.match(unit):
            raise AppError("OBJECTIVE_UNIT_INVALID", details=[{"field": "unit", "expected": "ISO 4217"}])
    elif unit != indicator.unit:
        raise AppError("OBJECTIVE_UNIT_INVALID", details=[{"field": "unit", "expected": indicator.unit}])
    if indicator.max_value is not None and cast(Decimal, body.target_value) > indicator.max_value:
        raise _invalid("target_value", "greater_than_maximum")
    if indicator.period_bound != (body.period_days is not None):
        raise _invalid("period_days", "missing" if indicator.period_bound else "not_allowed")


def create(auth: Authorized, site_id: uuid.UUID, body: ObjectiveCreate) -> ObjectiveVersion:
    _site_guard(auth, site_id)
    indicator = BY_CODE[body.indicator]
    if not readable(auth, indicator, site_id):
        # On ne fixe pas l'objectif d'un indicateur que l'on ne lit pas sur ce site.
        raise AppError("PERMISSION_DENIED")
    _check_definition(indicator, body)
    now = auth.clock.now()
    valid_from = body.valid_from or now
    if valid_from < now:
        raise AppError("OBJECTIVE_RETROACTIVE")
    if body.valid_until is not None and body.valid_until <= valid_from:
        raise _invalid("valid_until", "before_valid_from")
    latest = auth.db.execute(
        text(
            "SELECT coalesce(max(version), 0) FROM site_objective "
            "WHERE tenant_id = :tenant AND site_id = :site AND indicator = :indicator"
        ),
        {"tenant": auth.tenant_id, "site": site_id, "indicator": indicator.code},
    ).scalar_one()
    if latest != body.expected_version:
        raise AppError("VERSION_CONFLICT", details={"latest_version": latest})
    if body.action == "WITHDRAW" and latest == 0:
        raise AppError("STATE_TRANSITION_INVALID")
    objective_id = uuid.uuid4()
    values = {
        "id": objective_id,
        "tenant": auth.tenant_id,
        "site": site_id,
        "indicator": indicator.code,
        "version": latest + 1,
        "action": body.action,
        "target": body.target_value,
        "unit": body.unit,
        "direction": body.direction,
        "period": body.period_days,
        "from": valid_from,
        "until": body.valid_until,
        "reason": body.reason,
        "actor": auth.user_id,
        "now": now,
    }
    try:
        # Deux saisies simultanées de la même version : l'unicité en garde une seule (409 pour l'autre).
        with auth.db.begin_nested():
            auth.db.execute(
                text(
                    "INSERT INTO site_objective (site_objective_id, tenant_id, site_id, indicator, version, "
                    "action, target_value, unit, direction, period_days, valid_from, valid_until, reason, "
                    "created_by, created_at) VALUES (:id, :tenant, :site, :indicator, :version, :action, "
                    ":target, :unit, :direction, :period, :from, :until, :reason, :actor, :now)"
                ),
                values,
            )
    except IntegrityError as exc:
        auth.db.rollback()
        raise map_integrity_error(exc) from None
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="site.objective.create",
        entity_type="site_objective",
        entity_id=objective_id,
        site_id=site_id,
        after={
            "indicator": indicator.code,
            "version": latest + 1,
            "action": body.action,
            "target_value": None if body.target_value is None else str(body.target_value),
            "unit": body.unit,
            "direction": body.direction,
            "period_days": body.period_days,
            "valid_from": valid_from.isoformat(),
            "valid_until": None if body.valid_until is None else body.valid_until.isoformat(),
            "reason": body.reason,
        },
    )
    row = auth.db.execute(text(_SELECT + "WHERE site_objective_id = :id"), {"id": objective_id}).one()
    out = _version(row, display_names(auth.db, {auth.user_id}))
    auth.db.commit()
    return out
