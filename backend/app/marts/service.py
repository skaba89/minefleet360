"""API analytique des data marts (FINAL99 P11-11), en LECTURE SEULE (DATA_ENGINEERING_ARCHITECTURE.md §10.8).

Aucun calcul n'est refait ici : les lignes sont lues dans les vues des migrations 0116, 0121 (fait
rotations, P12-12), 0122 et 0123 (performance, mêmes lignes) par `read_mart_page`, qui s'exécutent sous la
RLS de l'appelant (sa société seulement).
Les droits par site, que la base ne porte pas, sont appliqués ici : `site_id` hors périmètre → 404
(indiscernable d'un site absent), sinon seules les lignes des sites couverts par la permission sont lues.
Export CSV borné et journalisé, sans personne ni identifiant technique (codes de site, de lieu et de
matière, numéros de parc).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from app.audit.contracts import record
from app.authz.dependencies import Authorized
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.http import PageParams
from app.data_quality.export import to_csv
from app.dispatch.cycle_statistics import SHORTEST_PLAUSIBLE_SECONDS
from app.dispatch.models import Material
from app.fleet.models import Vehicle
from app.marts.read import MAX_DAYS, last_source_at, read_mart_page
from app.marts.schemas import Fact, MartFreshness, MartProvenance
from app.organization.contracts import site_in_scope

# Borne technique de l'export (taille de réponse) ; `X-Export-Truncated` signale une coupure.
MAX_EXPORT_ROWS = 50_000
AUDIT_ACTION = "analytics.mart.export"


@dataclass(frozen=True)
class FactSpec:
    fact: Fact
    # Permission de lecture : celle de l'écran source (mêmes rôles, mêmes sites par construction).
    read_permission: str
    export_permission: str
    source: str
    source_kind: str
    rule_version: str
    source_tables: tuple[str, ...]
    reconciles_with: str
    grain: str
    day_basis: str
    dimension: str  # "material", "vehicle" ou "rotation"
    measures: tuple[str, ...]
    limits: tuple[str, ...]
    migration: str = "0116"


_COMMON_LIMITS = (
    "Calcul refait à chaque lecture (vues, aucune matérialisation) : une correction tardive change le fait "
    "dès la lecture suivante.",
    "Jour local du site : réconcilier avec un écran demande une période alignée sur les minuits locaux.",
)

FACTS: dict[str, FactSpec] = {
    spec.fact: spec
    for spec in (
        FactSpec(
            "production",
            "dispatch.indicators.read",
            "analytics.production.export",
            "mart_site_production_day",
            "VIEW",
            "mart-production-1",
            ("rotation", "mission", "weighing_ticket", "weighing_ticket_decision"),
            "GET /dispatch-indicators",
            "site × jour local × matière",
            "jour local du déchargement (rotation terminée), site de la mission",
            "material",
            (
                "rotations_completed",
                "cycle_seconds_total",
                "measured_rotations",
                "measured_net_kg",
                "pending_rotations",
                "pending_net_kg",
                "unweighed_rotations",
                "overload_tickets",
            ),
            (
                "Tonnage pesé seulement (pont-bascule ou saisie dégradée approuvée) ; jamais GPS ni capacité "
                "nominale : l'estimation de l'écran dispatch n'est pas reprise.",
                "Missions terminées et cycles trop courts de l'écran dispatch : absents du fait.",
            ),
        ),
        FactSpec(
            "fuel",
            "fuel.stock.read",
            "analytics.fuel.export",
            "mart_vehicle_fuel_day",
            "VIEW",
            "mart-fuel-1",
            ("fuel_issue", "fuel_issue_decision"),
            "GET /fuel/dashboard",
            "engin × site de la sortie × jour local",
            "jour local de la demande de sortie, site de la sortie",
            "vehicle",
            (
                "issues_requested",
                "approved_issues",
                "approved_liters",
                "approved_full_tank_issues",
                "rejected_issues",
                "pending_issues",
                "pending_liters",
            ),
            ("Volumes seulement : aucune valorisation (prix moyen pondéré réservé au coût complet).",),
        ),
        FactSpec(
            "maintenance",
            "maintenance.reliability.read",
            "analytics.maintenance.export",
            "mart_vehicle_maintenance_day",
            "VIEW",
            "mart-maintenance-1",
            ("work_order", "work_order_labour", "spare_part_movement"),
            "GET /maintenance/reliability",
            "engin × jour local de clôture d'OT",
            "jour local de clôture de l'OT, site ACTUEL de l'engin",
            "vehicle",
            (
                "work_orders_closed",
                "corrective_closed",
                "corrective_repair_seconds",
                "labour_minutes",
                "parts_issues_valued",
                "parts_issues_unvalued",
                "parts_cost_known",
                "parts_currency",
            ),
            (
                "Site actuel de l'engin (pas l'historique des affectations).",
                "Main-d'œuvre et pièces des OT clôturés ce jour ; le coût complet les date autrement.",
                "Coût pièces absent si plusieurs devises le même jour, ou si aucune sortie n'est valorisée "
                "(inconnu, pas zéro).",
            ),
            "0122",  # 0116 réécrite en une passe (P14-04), mêmes lignes
        ),
        FactSpec(
            "availability",
            "maintenance.reliability.read",
            "analytics.maintenance.export",
            "app.mart_vehicle_availability_day",
            "FUNCTION",
            "mart-availability-1",
            ("work_order", "vehicle", "vehicle_category", "site", "tenant"),
            "GET /maintenance/reliability",
            "engin × jour local (jours sans événement compris)",
            "jour local du site ACTUEL de l'engin ; durée de service bornée à l'instant du calcul",
            "vehicle",
            ("service_seconds", "downtime_seconds", "failures"),
            (
                "Site actuel de l'engin (pas l'historique des affectations).",
                "Le jour en cours est partiel : durée de service arrêtée à l'instant du calcul.",
            ),
            "0123",  # 0116 + filtre engin dans la fonction (P14-04), mêmes lignes
        ),
        FactSpec(
            "rotations",
            "dispatch.indicators.read",
            "analytics.rotations.export",
            "mart_rotation",
            "VIEW",
            "mart-rotation-1",
            ("rotation", "mission", "site", "tenant"),
            "GET /dispatch-indicators/cycles",
            "rotation terminée (une ligne par rotation)",
            "jour local du déchargement, site et trajet (origine, destination) de la mission",
            "rotation",
            ("cycle_seconds", "loading_seconds", "haul_seconds", "unloading_seconds"),
            (
                "Rotations terminées seulement ; rotations abandonnées absentes, comme dans l'écran.",
                "Aucun cycle n'est écarté par la vue : les cycles plus courts que "
                "`short_cycle_threshold_seconds` sont exclus des statistiques de l'écran des cycles et "
                "comptés à part (`short_cycles` de l'écran dispatch).",
                "Médiane, quartiles et rotations inhabituelles : non additifs, à recalculer sur la période "
                "à partir des lignes (aucun seuil stocké).",
            ),
            "0121",
        ),
    )
}


@dataclass(frozen=True)
class Query:
    start: date
    end: date
    site_id: uuid.UUID | None
    vehicle_id: uuid.UUID | None
    material_id: uuid.UUID | None


def short_cycle_threshold() -> Decimal:
    """Seuil des cycles trop courts de `/dispatch-indicators/cycles` (même expression, réglage courant)."""
    seconds = max(get_settings().rotation_min_cycle.total_seconds(), SHORTEST_PLAUSIBLE_SECONDS)
    return Decimal(str(seconds))


def _sites(auth: Authorized, q: Query) -> frozenset[uuid.UUID] | None:
    """Périmètre de sites lu : site choisi (couvert), sinon toute la société ou les sites de la permission."""
    if q.site_id is not None:
        if site_in_scope(auth.db, auth.scope, q.site_id) is None:
            raise AppError("NOT_FOUND")
        return frozenset({q.site_id})
    return None if auth.scope.tenant_wide else auth.scope.site_ids


def _check(auth: Authorized, spec: FactSpec, q: Query) -> frozenset[uuid.UUID] | None:
    sites = _sites(auth, q)
    if q.vehicle_id is not None:
        vehicle = auth.db.get(Vehicle, q.vehicle_id)  # RLS : société de l'appelant seulement
        if vehicle is None or not auth.scope.covers_site(vehicle.site_id):
            raise AppError("NOT_FOUND")
    if q.material_id is not None and auth.db.get(Material, q.material_id) is None:
        raise AppError("NOT_FOUND")
    if q.end < q.start:
        raise AppError("VALIDATION_ERROR", details=[{"field": "to", "type": "invalid_period"}])
    if (q.end - q.start).days >= MAX_DAYS:
        raise AppError("VALIDATION_ERROR", details=[{"field": "from", "type": "period_too_long"}])
    return sites


def _meta(auth: Authorized, spec: FactSpec, q: Query, sites: frozenset[uuid.UUID] | None) -> dict[str, Any]:
    return {
        "fact": spec.fact,
        "period_from": q.start,
        "period_to": q.end,
        "site_id": q.site_id,
        "freshness": MartFreshness(
            computed_at=auth.clock.now(),
            last_source_at=last_source_at(auth.db, spec.fact, site_ids=sites),
            materialized=False,
        ),
        "provenance": MartProvenance(
            source=spec.source,
            source_kind=spec.source_kind,
            migration=spec.migration,
            rule_version=spec.rule_version,
            source_tables=list(spec.source_tables),
            reconciles_with=spec.reconciles_with,
            grain=spec.grain,
            day_basis=spec.day_basis,
        ),
        "limits": [*_COMMON_LIMITS, *spec.limits],
    }


def read(auth: Authorized, fact: str, q: Query, page: PageParams) -> dict[str, Any]:
    spec = FACTS[fact]
    sites = _check(auth, spec, q)
    result = read_mart_page(
        auth.db,
        fact,
        start=q.start,
        end=q.end,
        site_ids=sites,
        vehicle_id=q.vehicle_id,
        material_id=q.material_id,
        limit=page.page_size,
        offset=page.offset,
    )
    extra: dict[str, Any] = {}
    if fact == "rotations":
        extra["short_cycle_threshold_seconds"] = short_cycle_threshold()
    return {
        **_meta(auth, spec, q, sites),
        **extra,
        "items": result.rows,
        "page": page.page,
        "page_size": page.page_size,
        "total": result.total,
    }


def _iso(value: datetime | None) -> str:
    return "" if value is None else value.astimezone(UTC).isoformat().replace("+00:00", "Z")


# Libellés de dimension de l'export (codes lisibles, jamais d'identifiant technique ni de personne).
_LABELS: dict[str, tuple[str, ...]] = {
    "material": ("material_code",),
    "vehicle": ("fleet_number",),
    "rotation": (
        "unloaded_at",
        "sequence",
        "origin_code",
        "destination_code",
        "fleet_number",
        "material_code",
    ),
}


def _cell(value: object) -> object:
    return _iso(value) if isinstance(value, datetime) else value


@dataclass(frozen=True)
class Export:
    content: str
    rows: int
    truncated: bool
    computed_at: datetime
    last_source_at: datetime | None
    rule_version: str
    source: str


def export(auth: Authorized, fact: str, q: Query) -> Export:
    """CSV « ; » BOM UTF-8, une ligne par ligne du fait ; codes à la place des identifiants ; journalisé."""
    spec = FACTS[fact]
    sites = _check(auth, spec, q)
    result = read_mart_page(
        auth.db,
        fact,
        start=q.start,
        end=q.end,
        site_ids=sites,
        vehicle_id=q.vehicle_id,
        material_id=q.material_id,
        limit=MAX_EXPORT_ROWS,
        offset=0,
    )
    header = ["day", "site_code", *_LABELS[spec.dimension], *spec.measures, "rule_version"]
    lines = [[_cell(row[col]) for col in header] for row in result.rows]
    meta = _meta(auth, spec, q, sites)
    truncated = result.total > len(lines)
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action=AUDIT_ACTION,
        entity_type="analytics_mart",
        site_id=q.site_id,
        after={
            "fact": fact,
            "from": q.start.isoformat(),
            "to": q.end.isoformat(),
            "vehicle_id": str(q.vehicle_id) if q.vehicle_id else None,
            "material_id": str(q.material_id) if q.material_id else None,
            "rows": len(lines),
            "total": result.total,
            "truncated": truncated,
            "rule_version": spec.rule_version,
            "format": "csv",
        },
    )
    return Export(
        to_csv(lines, header),
        len(lines),
        truncated,
        meta["freshness"].computed_at,
        meta["freshness"].last_source_at,
        spec.rule_version,
        spec.source,
    )


def export_headers(fact: str, out: Export, q: Query) -> dict[str, str]:
    stamp = out.computed_at.strftime("%Y%m%d%H%M")
    return {
        "Content-Disposition": f'attachment; filename="analytique-{fact}-{q.start}-{q.end}-{stamp}.csv"',
        "X-Export-Rows": str(out.rows),
        "X-Export-Truncated": "true" if out.truncated else "false",
        "X-Computed-At": _iso(out.computed_at),
        "X-Last-Source-At": _iso(out.last_source_at),
        "X-Rule-Version": out.rule_version,
        "X-Source": out.source,
        "Cache-Control": "no-store",
    }
