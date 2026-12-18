"""Lecture consolidée des signaux ouverts : droits par source, filtres, pagination sur un seul instantané."""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, and_, cast, func, null, select, true, union_all

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope
from app.control_tower.reminders import RULES, addressed_to_me, reminder_level
from app.control_tower.schemas import (
    SignalCategory,
    SignalNature,
    SignalOut,
    SignalPage,
    SignalResponsible,
    SignalState,
    SiteOverview,
    SiteOverviewPage,
    SiteSourceOverview,
    SourceCoverage,
)
from app.control_tower.sources import BY_SOURCE, SOURCES, SourceSpec, readable_scope, within
from app.core.errors import AppError
from app.core.http import PageParams
from app.fleet.models import Vehicle
from app.identity.contracts import display_names
from app.organization.contracts import site_in_scope
from app.organization.models import Site

# Modules qui affichent le nom du responsable à tous leurs lecteurs (atelier : déjà masqué en base si besoin).
NAMED_SOURCES = frozenset({"WORK_ORDER", "HSE_ACTION", "FUEL_PUMP_ANOMALY", "DATA_QUALITY_ANOMALY"})


@dataclass(frozen=True)
class SignalFilters:
    site_id: uuid.UUID | None = None
    vehicle_id: uuid.UUID | None = None
    fleet_number: str | None = None
    category: SignalCategory | None = None
    nature: SignalNature | None = None
    severity: str | None = None  # « NONE » : la source n'attribue pas de criticité
    state: SignalState | None = None
    responsible_user_id: uuid.UUID | None = None
    overdue_only: bool = False
    reminders_only: bool = False
    occurred_from: datetime | None = None
    occurred_to: datetime | None = None


def list_signals(auth: Authorized, page: PageParams, filters: SignalFilters) -> SignalPage:
    if (
        filters.occurred_from is not None
        and filters.occurred_to is not None
        and filters.occurred_from >= filters.occurred_to
    ):
        raise AppError("VALIDATION_ERROR", details=[{"field": "occurred_to", "type": "before_occurred_from"}])
    if filters.site_id is not None and site_in_scope(auth.db, auth.scope, filters.site_id) is None:
        raise AppError("NOT_FOUND")
    readable = {spec.source: _scope_on(auth, spec, filters.site_id) for spec in SOURCES}
    selected = [
        (spec, scope)
        for spec in SOURCES
        if (scope := readable[spec.source]) is not None
        and filters.category in (None, spec.category)
        and filters.nature in (None, spec.nature)
        and (not filters.reminders_only or spec.source in RULES)
    ]
    rows, total = _page(auth, page, filters, selected)
    names = display_names(
        auth.db, {r.responsible_id for r in rows if r.source in NAMED_SOURCES and r.responsible_id}
    )
    now = auth.clock.now()
    return SignalPage(
        items=[_out(row, names, now) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
        generated_at=now,
        sources=_coverage(auth, filters.site_id, readable),
    )


def _scope_on(auth: Authorized, spec: SourceSpec, site_id: uuid.UUID | None) -> PermissionScope | None:
    """Portée de la permission D'ORIGINE ; None si elle manque, ou ne couvre pas le site demandé."""
    scope = readable_scope(auth, spec.source)
    if scope is None or (site_id is not None and not scope.covers_site(site_id)):
        return None
    return scope


def _page(
    auth: Authorized,
    page: PageParams,
    filters: SignalFilters,
    selected: list[tuple[SourceSpec, PermissionScope]],
) -> tuple[list[Any], int]:
    if not selected:
        return [], 0
    merged = union_all(*(spec.query(auth, scope) for spec, scope in selected)).subquery("merged")
    c = merged.c
    conditions = []
    if filters.site_id is not None:
        conditions.append(c.site_id == filters.site_id)
    if filters.vehicle_id is not None:
        conditions.append(c.vehicle_id == filters.vehicle_id)
    if filters.fleet_number:
        conditions.append(
            c.vehicle_id.in_(
                select(Vehicle.vehicle_id).where(
                    Vehicle.tenant_id == auth.tenant_id,
                    func.strpos(Vehicle.fleet_number_norm, func.lower(filters.fleet_number)) > 0,
                )
            )
        )
    if filters.severity is not None:
        conditions.append(
            c.severity.is_(None) if filters.severity == "NONE" else c.severity == filters.severity
        )
    if filters.state is not None:
        conditions.append(c.state == filters.state)
    if filters.responsible_user_id is not None:
        conditions.append(c.responsible_id == filters.responsible_user_id)
    if filters.overdue_only:
        conditions.append(c.due_at <= auth.clock.now())
    if filters.reminders_only:
        conditions.append(addressed_to_me(auth, c))
    if filters.occurred_from is not None:
        conditions.append(c.occurred_at >= filters.occurred_from)
    if filters.occurred_to is not None:
        conditions.append(c.occurred_at < filters.occurred_to)
    signals = select(merged).where(*conditions).cte("signals")
    # Total et page issus de la même requête, donc du même instantané ; ordre total (aucun doublon ni trou
    # entre deux pages tant que les données ne changent pas).
    order = (signals.c.occurred_at.desc(), signals.c.source, signals.c.signal_id)
    window = select(signals).order_by(*order).offset(page.offset).limit(page.page_size).subquery("page")
    counted = select(func.count().label("total")).select_from(signals).subquery("counted")
    rows = auth.db.execute(
        select(counted.c.total, window, Vehicle.fleet_number.label("fleet_number"))
        .select_from(counted)
        .outerjoin(window, true())
        .outerjoin(
            Vehicle, and_(Vehicle.tenant_id == auth.tenant_id, Vehicle.vehicle_id == window.c.vehicle_id)
        )
        .order_by(window.c.occurred_at.desc(), window.c.source, window.c.signal_id)
    ).all()
    return [row for row in rows if row.signal_id is not None], int(rows[0].total)


def _out(row: Any, names: dict[uuid.UUID, str], now: datetime) -> SignalOut:
    spec = BY_SOURCE[row.source]
    return SignalOut(
        source=spec.source,
        signal_id=row.signal_id,
        category=spec.category,
        nature=spec.nature,
        code=row.code,
        reference=row.reference,
        severity=row.severity,
        state=row.state,
        source_state=row.source_state,
        site_id=row.site_id,
        vehicle_id=row.vehicle_id,
        vehicle_fleet_number=row.fleet_number,
        immobilizing=row.immobilizing,
        responsible=SignalResponsible(
            status=row.responsible_status,
            user_id=row.responsible_id,
            # Sinon un nom lu pour une source autorisée s'afficherait aussi sur celles qui le réservent.
            display_name=names.get(row.responsible_id) if row.source in NAMED_SOURCES else None,
        ),
        occurred_at=row.occurred_at,
        due_at=row.due_at,
        overdue=row.due_at is not None and row.due_at <= now,
        reminder=reminder_level(row, now),
        provenance=row.provenance,
        link=spec.link.format(id=row.target),
    )


def _coverage(
    auth: Authorized, site_id: uuid.UUID | None, readable: dict[Any, PermissionScope | None]
) -> list[SourceCoverage]:
    def fed(spec: SourceSpec, scope: PermissionScope) -> bool:
        if spec.fed is None:
            return True
        return bool(
            auth.db.scalar(
                select(
                    spec.fed(auth, lambda col: col == site_id if site_id is not None else within(scope, col))
                )
            )
        )

    out = []
    for spec in SOURCES:
        scope = readable[spec.source]
        covered: list[uuid.UUID] | None = None
        status = "AVAILABLE"
        if scope is None:
            status = "NOT_AUTHORIZED"
        else:
            # Sites visibles ici par une autre source mais pas par celle-ci : lecture partielle, dite telle.
            if (
                site_id is None
                and not scope.tenant_wide
                and (auth.scope.tenant_wide or auth.scope.site_ids - scope.site_ids)
            ):
                status, covered = "PARTIAL", sorted(scope.site_ids)
            if not fed(spec, scope):
                status = "NO_DATA"
        out.append(
            SourceCoverage(
                source=spec.source,
                category=spec.category,
                nature=spec.nature,
                status=status,
                covered_site_ids=covered,
            )
        )
    return out


def list_sites(auth: Authorized, page: PageParams) -> SiteOverviewPage:
    """Signaux ouverts et fraîcheur des mesures, par site et par source, sur les sites de la portée.

    Un site désactivé reste listé : ses signaux ouverts ne doivent pas disparaître avec lui.
    """
    visible = select(Site.site_id, Site.status, Site.code).where(
        Site.tenant_id == auth.tenant_id, within(auth.scope, Site.site_id)
    )
    total = auth.db.scalar(select(func.count()).select_from(visible.subquery())) or 0
    sites = auth.db.execute(
        visible.order_by(Site.code, Site.site_id).offset(page.offset).limit(page.page_size)
    ).all()
    ids = [site.site_id for site in sites]
    scopes = {spec.source: readable_scope(auth, spec.source) for spec in SOURCES}
    counts = _site_counts(auth, ids, scopes)
    fed, latest = _site_feeds(auth, ids, scopes)

    def overview(spec: SourceSpec, site_id: uuid.UUID) -> SiteSourceOverview:
        scope, key = scopes[spec.source], (spec.source, site_id)
        status = "AVAILABLE"
        if scope is None or not scope.covers_site(site_id):
            status = "NOT_AUTHORIZED"
        elif spec.fed is not None and key not in fed and key not in counts:
            status = "NO_DATA"
        row = counts.get(key)
        read = status == "AVAILABLE"
        return SiteSourceOverview(
            source=spec.source,
            category=spec.category,
            status=status,
            open=(row.open if row else 0) if read else None,
            new=(row.new if row else 0) if read else None,
            critical=(row.critical if row else 0) if read and spec.rated else None,
            oldest_open_at=row.oldest if row else None,
            last_measured_at=latest.get(key),
        )

    return SiteOverviewPage(
        items=[
            SiteOverview(
                site_id=site.site_id,
                site_status=site.status,
                sources=[overview(spec, site.site_id) for spec in SOURCES],
            )
            for site in sites
        ],
        page=page.page,
        page_size=page.page_size,
        total=total,
        generated_at=auth.clock.now(),
    )


def _site_counts(
    auth: Authorized, ids: list[uuid.UUID], scopes: dict[Any, PermissionScope | None]
) -> dict[tuple[str, uuid.UUID], Any]:
    """Mêmes requêtes que la liste : un compteur ne peut pas contredire les signaux affichés."""
    queries = [spec.query(auth, scope) for spec in SOURCES if (scope := scopes[spec.source]) is not None]
    if not queries or not ids:
        return {}
    c = union_all(*queries).subquery("merged").c
    rows = auth.db.execute(
        select(
            c.source,
            c.site_id,
            func.count().label("open"),
            func.count().filter(c.state == "NEW").label("new"),
            func.count().filter(c.severity == "CRITICAL").label("critical"),
            func.min(c.occurred_at).label("oldest"),
        )
        .where(c.site_id.in_(ids))
        .group_by(c.source, c.site_id)
    ).all()
    return {(row.source, row.site_id): row for row in rows}


def _site_feeds(
    auth: Authorized, ids: list[uuid.UUID], scopes: dict[Any, PermissionScope | None]
) -> tuple[set[tuple[str, uuid.UUID]], dict[tuple[str, uuid.UUID], datetime]]:
    """Réception et dernière mesure des sources automatiques, sur les seuls sites de leur permission."""
    fed: set[tuple[str, uuid.UUID]] = set()
    latest: dict[tuple[str, uuid.UUID], datetime] = {}
    for spec in SOURCES:
        scope = scopes[spec.source]
        if scope is None or spec.fed is None:
            continue
        latest_at = (
            spec.latest(auth, Site.site_id).correlate(Site).scalar_subquery()
            if spec.latest is not None
            else cast(null(), DateTime(timezone=True))
        )
        rows = auth.db.execute(
            select(
                Site.site_id,
                spec.fed(auth, lambda col: col == Site.site_id).label("fed"),
                latest_at.label("latest"),
            ).where(Site.tenant_id == auth.tenant_id, Site.site_id.in_(ids), within(scope, Site.site_id))
        ).all()
        fed |= {(spec.source, row.site_id) for row in rows if row.fed}
        latest |= {(spec.source, row.site_id): row.latest for row in rows if row.latest is not None}
    return fed, latest
