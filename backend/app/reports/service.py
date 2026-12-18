"""Rapports périodiques (FINAL99 P9-21), déterministes et en LECTURE SEULE (docs/REPORTS.md).

Aucun calcul n'est refait ici. Un rapport regroupe, par sections :
- des **chiffres** : soit les cartes des cockpits (P9-23), rendues par la même fonction et donc identiques au
  chiffre près, soit un champ lu tel quel dans une source (GPS) ;
- des **tableaux** recopiés champ à champ depuis la route ou le service du module d'origine.
Chaque lecture se fait avec la permission du module d'origine et ses sites : un rôle n'obtient que les
éléments de ses modules, sur le site choisi. La permission `supervision.report.read` n'ouvre aucune donnée.
Une valeur absente reste absente (jamais zéro) ; une méthode non validée ne produit aucun chiffre ; la seule
prévision reprise est celle du carburant (P9-13), avec son évaluation et sa fourchette.
"""

import dataclasses
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.cockpits.service import (
    BY_CODE as CARDS,
)
from app.cockpits.service import (
    PERIODS,
    SOURCES,
    Context,
    Figure,
    _card,
    _cutoff,
    _exact,
    _none,
)
from app.core.errors import AppError
from app.core.http import PageParams
from app.organization.contracts import site_in_scope
from app.organization.models import Site
from app.reports.schemas import (
    COMPUTED_BY,
    ItemPeriod,
    ReportCode,
    ReportFigure,
    ReportOut,
    ReportSection,
    ReportSite,
    ReportSummary,
    ReportTable,
)

GPS_WINDOW_MINUTES = 1440  # fenêtre maximale de `GET /gps/metrics`
ROW_LIMIT = 500  # lignes recopiées au plus par tableau ; `truncated` le signale
_ONE = PageParams(page=1, page_size=1)
GPS_ALERT_KINDS = {
    "OVERSPEED": "Excès de vitesse",
    "RESTRICTED_ZONE_ENTRY": "Entrée en zone interdite",
    "SITE_BOUNDARY_EXIT": "Sortie du périmètre du site",
    "SIGNAL_LOST": "Perte de signal",
}


# --- Sources propres aux rapports (en plus de celles des cockpits) ------------------------------------


@dataclass
class ReportContext(Context):
    _site_codes: dict[uuid.UUID, str] | None = None

    def source(self, name: str) -> Any:
        if name not in EXTRA_SOURCES:
            return super().source(name)
        if name not in self._cache:
            spec = EXTRA_SOURCES[name]
            self._cache[name] = spec.read(self, self.as_reader(spec.permission))
        return self._cache[name]

    def site_code(self, site_id: uuid.UUID) -> str:
        """Code d'un site déjà présent dans une ligne lue par la source (jamais d'identifiant recopié)."""
        if self._site_codes is None:
            rows = self.auth.db.execute(
                select(Site.site_id, Site.code).where(Site.tenant_id == self.auth.tenant_id)
            ).all()
            self._site_codes = {row.site_id: row.code for row in rows}
        return self._site_codes.get(site_id, "?")


@dataclass(frozen=True)
class ExtraSource:
    permission: str
    route: str
    period: ItemPeriod
    read: Callable[[ReportContext, Authorized], Any]


def _on_site(ctx: ReportContext, auth: Authorized) -> Authorized:
    """Portée réduite au site choisi, pour une source qui n'a pas de paramètre de site (`/gps/metrics`)."""
    if ctx.site_id is None:
        return auth
    scope = dataclasses.replace(auth.scope, tenant_wide=False, site_ids=frozenset({ctx.site_id}))
    return Authorized(auth.principal, scope, auth.db, auth.clock)


def _fuel_analysis(ctx: ReportContext, auth: Authorized) -> Any:
    from app.fuel import dashboard

    out = dashboard.fuel_dashboard(auth, site_id=ctx.site_id, from_at=ctx.start, to_at=ctx.end, analysis=True)
    return out["analysis"]


def _gps_metrics(ctx: ReportContext, auth: Authorized) -> Any:
    from app.fleet.gps_metrics import gps_quality_metrics

    return gps_quality_metrics(_on_site(ctx, auth), GPS_WINDOW_MINUTES)


def _gps_alerts(ctx: ReportContext, auth: Authorized) -> dict[str, int]:
    from app.fleet.gps_alert_router import list_gps_alerts

    def total(kind: Any) -> int:
        page = list_gps_alerts(auth, _ONE, site_id=ctx.site_id, kind=kind, unacknowledged=True)
        return page.total

    return {"TOTAL": total(None), **{kind: total(kind) for kind in GPS_ALERT_KINDS}}


EXTRA_SOURCES: dict[str, ExtraSource] = {
    "fuel_analysis": ExtraSource(
        "fuel.stock.read", "GET /fuel/dashboard?analysis=true", "PERIOD", _fuel_analysis
    ),
    "gps_metrics": ExtraSource(
        "fleet.gps.history", f"GET /gps/metrics?minutes={GPS_WINDOW_MINUTES}", "LAST_24H", _gps_metrics
    ),
    "gps_alerts": ExtraSource(
        "fleet.gps_alert.read", "GET /gps/alerts?unacknowledged=true", "INSTANT", _gps_alerts
    ),
}


def _source_spec(name: str) -> tuple[str, str, ItemPeriod]:
    if name in EXTRA_SOURCES:
        spec = EXTRA_SOURCES[name]
        return spec.permission, spec.route, spec.period
    cockpit = SOURCES[name]
    return cockpit.permission, cockpit.route, cockpit.period


# --- Chiffres propres aux rapports (GPS) -------------------------------------------------------------


@dataclass(frozen=True)
class Extra:
    code: str
    title: str
    module: str
    source: str
    field: str
    read: Callable[[Any], Figure]
    definition: str
    link: str
    period: ItemPeriod | None = None  # sinon celle de la source


def _p95(out: Any) -> Figure:
    value = out.ingestion_latency.p95_s
    if value is None:
        return _none("Aucune position reçue sur 24 h")
    return _exact(value, "s", f"Sur {out.positions_count} position(s) reçue(s)", 1)


EXTRAS: dict[str, Extra] = {
    extra.code: extra
    for extra in (
        Extra(
            "GPS_POSITIONS_24H",
            "Positions GPS reçues",
            "gps",
            "gps_metrics",
            "positions_count",
            lambda m: _exact(m.positions_count, "position(s)", "Reçues sur les 24 dernières heures", 0),
            "Positions reçues par la plateforme pendant les 24 dernières heures (date de réception).",
            "/flotte-gps",
        ),
        Extra(
            "GPS_LATENCY_P95",
            "Délai de réception (95 %)",
            "gps",
            "gps_metrics",
            "ingestion_latency.p95_s",
            _p95,
            "95e centile de (réception − horodatage du boîtier), positions reçues sur 24 h.",
            "/flotte-gps",
        ),
        Extra(
            "GPS_VEHICLES_REPORTING",
            "Engins suivis",
            "gps",
            "gps_metrics",
            "freshness.vehicles_reporting",
            lambda m: _exact(m.freshness.vehicles_reporting, "engin(s)", "Au moins une position connue", 0),
            "Engins ayant au moins une position enregistrée, à l'instant de lecture.",
            "/flotte-gps",
            "INSTANT",
        ),
        Extra(
            "GPS_STALE_VEHICLES",
            "Engins au signal ancien",
            "gps",
            "gps_metrics",
            "freshness.stale_count",
            lambda m: _exact(m.freshness.stale_count, "engin(s)", "Dernière position de plus de 30 min", 0),
            "Engins dont la dernière position date de plus de 30 minutes, à l'instant de lecture.",
            "/flotte-gps",
            "INSTANT",
        ),
        Extra(
            "GPS_OPEN_ALERTS",
            "Alertes GPS non prises en compte",
            "gps",
            "gps_alerts",
            "total",
            lambda a: _exact(a["TOTAL"], "alerte(s)", "Sans prise en compte enregistrée", 0),
            "Alertes GPS (vitesse, zone interdite, sortie de site, perte de signal) non prises en compte, "
            "à l'instant de lecture.",
            "/flotte-gps",
        ),
    )
}


# --- Tableaux recopiés depuis la source ---------------------------------------------------------------


def _text(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "oui" if value else "non"
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


@dataclass(frozen=True)
class Table:
    code: str
    title: str
    source: str
    field: str
    definition: str
    columns: tuple[str, ...]
    rows: Callable[[ReportContext, Any], list[list[Any]]]
    limits: tuple[str, ...] = ()
    period: ItemPeriod | None = None


def _production_rows(ctx: ReportContext, out: Any) -> list[list[Any]]:
    return [
        [
            ctx.site_code(r.site_id),
            r.material_name,
            r.missions_completed,
            r.rotations_completed,
            r.avg_cycle_seconds,
            r.measured_rotations,
            r.measured_net_kg,
            r.pending_rotations,
            r.estimated_rotations,
            r.rotations_without_estimate,
        ]
        for r in out.rows
    ]


def _reliability_rows(ctx: ReportContext, out: Any) -> list[list[Any]]:
    return [
        [
            v.fleet_number,
            ctx.site_code(v.site_id),
            v.vehicle_status,
            v.availability_percent,
            v.failures,
            v.downtime_hours,
            v.mttr_hours,
            v.mtbf_hours,
            v.utilization_percent,
        ]
        for v in out.vehicles
    ]


def _fuel_site_rows(ctx: ReportContext, out: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            s["site_code"],
            s["distributed_liters"],
            s["weekly"]["value"],
            s["weekly"]["status"],
            s["weekly"]["median"],
            s["weekly"]["sample_size"],
            s["weekly"]["minimum_sample_size"],
            s["vehicles_assessed"],
            s["vehicles_with_deviation"],
            s["vehicles_insufficient_history"],
        ]
        for s in out["sites"]
    ]


def _forecast_rows(ctx: ReportContext, out: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            ctx.site_code(t["site_id"]),
            t["tank_code"],
            t["fuel_type"],
            t["status"],
            t["history_days"],
            t["minimum_history_days"],
            len(t["folds"]),
            t["error_share"],
            t["high_error"],
            t["daily_low_liters"],
            t["daily_mean_liters"],
            t["daily_high_liters"],
            t["available_liters"],
            t["horizon_days"],
            t["projected_stock_low_liters"],
            t["projected_stock_liters"],
            t["projected_stock_high_liters"],
            t["days_of_cover_low"],
            t["days_of_cover"],
            t["days_of_cover_high"],
        ]
        for t in out["tanks"]
    ]


def _gps_alert_rows(ctx: ReportContext, out: dict[str, int]) -> list[list[Any]]:
    return [[label, out[kind]] for kind, label in GPS_ALERT_KINDS.items()]


def _check_rows(domains: Iterable[str] | None) -> Callable[[ReportContext, Any], list[list[Any]]]:
    from app.data_quality.summary import LABELS

    wanted = set(domains) if domains is not None else None

    def rows(ctx: ReportContext, out: Any) -> list[list[Any]]:
        return [
            [
                c.code,
                LABELS[c.code],
                c.domain,
                "Période" if c.period_bound else "État présent",
                c.examined,
                c.to_review,
                c.status,
            ]
            for c in out.checks
            if wanted is None or c.domain in wanted
        ]

    return rows


_CHECK_COLUMNS = ("Contrôle", "Libellé", "Domaine", "Portée", "Examinés", "À vérifier", "Statut")
_CHECK_LIMIT = (
    "Totaux seulement, sans exemple ni référence ; un constat est à vérifier, ce n'est pas une faute. "
    "Contrôles non exécutés faute de droit sur leur module : absents du tableau (docs/DATA_QUALITY.md).",
)
_WORK_VALUES = "Seuils de travail, non validés par un exploitant (docs/FUEL_INVENTORY.md)."

TABLES: dict[str, Table] = {
    table.code: table
    for table in (
        Table(
            "PRODUCTION_BY_MATERIAL",
            "Activité par site et matière",
            "dispatch",
            "rows[]",
            "Rotations terminées de la période par site et matière ; mesuré, en attente et sans pesée "
            "séparés.",
            (
                "Site",
                "Matière",
                "Missions terminées",
                "Rotations terminées",
                "Temps de rotation moyen (s)",
                "Rotations pesées",
                "Poids net mesuré (kg)",
                "Rotations en attente de pesée",
                "Rotations sans pesée (avec estimation)",
                "Rotations sans pesée ni estimation",
            ),
            _production_rows,
            ("Aucune estimation n'est additionnée au poids mesuré.",),
        ),
        Table(
            "RELIABILITY_BY_VEHICLE",
            "Fiabilité par engin",
            "reliability",
            "vehicles[]",
            "Disponibilité, pannes, immobilisation, MTTR, MTBF et utilisation de chaque engin sur la "
            "période.",
            (
                "Engin",
                "Site",
                "Statut",
                "Disponibilité (%)",
                "Pannes",
                "Immobilisation (h)",
                "MTTR (h)",
                "MTBF (h)",
                "Utilisation (%)",
            ),
            _reliability_rows,
            ("Selon les ordres de travail et relevés d'horamètre saisis (docs/LIVRAISON_FIABILITE.md).",),
        ),
        Table(
            "FUEL_SITE_DEVIATIONS",
            "Écarts de consommation par site",
            "fuel_analysis",
            "analysis.sites[]",
            "Volume distribué des 7 derniers jours comparé aux semaines précédentes du même site "
            "(médiane et écart absolu médian), effectif minimal exigé.",
            (
                "Site",
                "Distribué sur la période (L)",
                "Distribué sur 7 jours (L)",
                "Statut",
                "Médiane hebdomadaire (L)",
                "Semaines d'historique",
                "Semaines exigées",
                "Engins évalués",
                "Engins avec écart",
                "Engins à historique insuffisant",
            ),
            _fuel_site_rows,
            ("Un écart est une anomalie à vérifier, pas une cause.", _WORK_VALUES),
        ),
        Table(
            "FUEL_FORECAST",
            "Prévision de consommation et de stock par cuve (évaluée)",
            "fuel_analysis",
            "analysis.tanks[]",
            "Moyenne journalière des 28 derniers jours, évaluée sur 2 à 4 essais (28 j d'apprentissage, "
            "7 j de test) ; fourchette = moyenne ± erreur relative mesurée ; horizon 7 jours.",
            (
                "Site",
                "Cuve",
                "Carburant",
                "Statut de la prévision",
                "Historique (j)",
                "Historique exigé (j)",
                "Essais d'évaluation",
                "Erreur relative mesurée",
                "Erreur élevée (> 50 %)",
                "Consommation journalière basse (L)",
                "Consommation journalière moyenne (L)",
                "Consommation journalière haute (L)",
                "Stock disponible (L)",
                "Horizon (j)",
                "Stock projeté bas (L)",
                "Stock projeté central (L)",
                "Stock projeté haut (L)",
                "Autonomie basse (j)",
                "Autonomie centrale (j)",
                "Autonomie haute (j)",
            ),
            _forecast_rows,
            (
                "Seule prévision de l'application : aucune autre n'est publiée sans évaluation.",
                "Statut INSUFFICIENT_DATA : historique trop court, aucune valeur.",
                "La suggestion de réapprovisionnement dépend du délai saisi : écran Carburant.",
                _WORK_VALUES,
            ),
            "INSTANT",
        ),
        Table(
            "GPS_ALERTS_BY_KIND",
            "Alertes GPS non prises en compte, par type",
            "gps_alerts",
            "total par kind",
            "Nombre d'alertes sans prise en compte, par type, à l'instant de lecture.",
            ("Type", "Non prises en compte"),
            _gps_alert_rows,
        ),
        Table(
            "GPS_QUALITY_CHECKS",
            "Contrôles de qualité des données GPS",
            "quality",
            "checks[] (domaine GPS)",
            "Contrôles de qualité du domaine GPS (horloge suspecte, positions hors affectation, "
            "refus répétés).",
            _CHECK_COLUMNS,
            _check_rows(("GPS",)),
            _CHECK_LIMIT,
        ),
        Table(
            "QUALITY_CHECKS",
            "Contrôles de qualité des données",
            "quality",
            "checks[]",
            "Chaque contrôle exécuté : données examinées, constats à vérifier, statut.",
            _CHECK_COLUMNS,
            _check_rows(None),
            _CHECK_LIMIT,
        ),
    )
}


# --- Catalogue des rapports ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Section:
    code: str
    title: str
    module: str
    figures: tuple[str, ...] = ()
    tables: tuple[str, ...] = ()
    limits: tuple[str, ...] = ()


@dataclass(frozen=True)
class Report:
    code: ReportCode
    title: str
    # Rôles destinataires (proposition à valider : docs/REPORTS.md), alignés sur les publics des cockpits.
    audience: frozenset[str]
    sections: tuple[Section, ...]
    limits: tuple[str, ...] = field(default=())


_PROFIT_LIMITS = (
    "Marge par contrat : méthode de répartition des coûts non validée (docs/REPARTITION_COUTS_CONTRATS.md), "
    "aucun chiffre.",
    "Marge par site : contribution sur coûts directs, frais généraux non saisis ; aucun chiffre si un site "
    "a des revenus ou des coûts incomplets.",
)
_PROFITABILITY = Section(
    "PROFITABILITY",
    "Rentabilité",
    "finance",
    ("OPERATING_COST", "REVENUE", "SITE_MARGIN", "CONTRACT_MARGIN"),
    limits=_PROFIT_LIMITS,
)
_HSE_LIMIT = ("Aucun taux de fréquence ni de gravité : heures travaillées non saisies.",)

REPORTS: tuple[Report, ...] = (
    Report(
        "DIRECTION",
        "Direction",
        frozenset({"DIRECTION", "AUDITOR"}),
        (
            Section(
                "FLEET",
                "Parc et maintenance",
                "maintenance",
                ("FLEET_AVAILABLE_SHARE", "TECHNICAL_AVAILABILITY", "OPEN_WORK_ORDERS"),
            ),
            Section(
                "PRODUCTION", "Production", "dispatch", ("MEASURED_TONNAGE", "PRODUCTIVITY", "CYCLE_TIME")
            ),
            Section("FUEL", "Carburant", "carburant", ("FUEL_DISTRIBUTED", "FUEL_OPEN_ANOMALIES")),
            Section("HSE", "HSE", "hse", ("HSE_LOST_TIME", "HSE_OPEN_INCIDENTS"), limits=_HSE_LIMIT),
            Section("DATA_QUALITY", "Qualité des données", "qualité", ("DATA_QUALITY_FINDINGS",)),
            _PROFITABILITY,
        ),
    ),
    Report(
        "PRODUCTION",
        "Production",
        frozenset({"OPS_MANAGER", "DISPATCHER", "DIRECTION", "AUDITOR"}),
        (
            Section(
                "ACTIVITY",
                "Rotations et tonnage",
                "dispatch",
                ("OPEN_MISSIONS", "CYCLE_TIME", "MEASURED_TONNAGE", "PENDING_WEIGHINGS"),
                ("PRODUCTION_BY_MATERIAL",),
                ("Tonnage : pesées valides seulement ; le GPS ne prouve pas une charge.",),
            ),
            Section(
                "EQUIPMENT", "Engins", "maintenance", ("FLEET_AVAILABLE_SHARE", "UTILIZATION", "PRODUCTIVITY")
            ),
        ),
    ),
    Report(
        "MAINTENANCE",
        "Maintenance",
        frozenset({"WORKSHOP_CHIEF", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            Section(
                "RELIABILITY",
                "Fiabilité",
                "maintenance",
                ("TECHNICAL_AVAILABILITY", "MTBF", "MTTR", "UTILIZATION"),
                ("RELIABILITY_BY_VEHICLE",),
            ),
            Section(
                "WORKSHOP",
                "Atelier et état du parc",
                "maintenance",
                ("OPEN_WORK_ORDERS", "FLEET_IN_MAINTENANCE", "FLEET_UNAVAILABLE"),
            ),
            Section("COST", "Coût", "finance", ("OPERATING_COST",)),
        ),
    ),
    Report(
        "FUEL",
        "Carburant",
        frozenset({"FUEL_MANAGER", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            Section(
                "MOVEMENTS",
                "Mouvements de stock",
                "carburant",
                ("FUEL_DISTRIBUTED", "FUEL_RECEIVED", "FUEL_STOCKTAKE_VARIANCE"),
            ),
            Section(
                "ANOMALIES",
                "Anomalies et écarts",
                "carburant",
                ("FUEL_OPEN_ANOMALIES", "FUEL_STOCK_ALERTS"),
                ("FUEL_SITE_DEVIATIONS",),
            ),
            Section("FORECAST", "Prévision évaluée", "carburant", tables=("FUEL_FORECAST",)),
        ),
    ),
    Report(
        "HSE",
        "HSE",
        frozenset({"HSE", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            Section(
                "HSE",
                "Incidents, actions et inspections",
                "hse",
                (
                    "HSE_INCIDENTS",
                    "HSE_LOST_TIME",
                    "HSE_OPEN_INCIDENTS",
                    "HSE_OVERDUE_ACTIONS",
                    "HSE_FAILED_INSPECTIONS",
                ),
                limits=_HSE_LIMIT,
            ),
        ),
    ),
    Report(
        "GPS",
        "GPS",
        frozenset({"OPS_MANAGER", "DISPATCHER", "HSE", "DIRECTION", "AUDITOR"}),
        (
            Section(
                "TRACKING",
                "Suivi des positions",
                "gps",
                ("GPS_POSITIONS_24H", "GPS_LATENCY_P95", "GPS_VEHICLES_REPORTING", "GPS_STALE_VEHICLES"),
                limits=(
                    "Fenêtre fixe des 24 dernières heures (source GPS), quelle que soit la période choisie.",
                    "Agrégats seulement : aucune position, aucun trajet, rien de rattachable à une personne.",
                ),
            ),
            Section("ALERTS", "Alertes", "gps", ("GPS_OPEN_ALERTS",), ("GPS_ALERTS_BY_KIND",)),
            Section("QUALITY", "Qualité des données GPS", "qualité", tables=("GPS_QUALITY_CHECKS",)),
        ),
    ),
    Report(
        "DATA_QUALITY",
        "Qualité des données",
        frozenset({"OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (Section("CHECKS", "Contrôles", "qualité", ("DATA_QUALITY_FINDINGS",), ("QUALITY_CHECKS",)),),
    ),
    Report(
        "PROFITABILITY",
        "Rentabilité",
        frozenset({"FINANCE", "DIRECTION", "AUDITOR"}),
        (_PROFITABILITY,),
    ),
)
BY_REPORT = {r.code: r for r in REPORTS}

LIMITS = (
    "Périodes de 7, 30 ou 90 jours arrêtées aux 5 minutes rondes ; les mois civils ne sont pas proposés.",
    "Chaque élément porte sa nature de période : période choisie, jours glissants, état présent ou 24 h.",
    "Un tiret signale une donnée absente, jamais un zéro ; « ≥ » une valeur minimale.",
    "Objectifs de site non repris : voir les cockpits (/cockpits) avec un site choisi.",
    "Aucune valeur ni seuil validé par un exploitant ; seuils de travail signalés comme tels.",
)


# --- Droits -------------------------------------------------------------------------------------------


def figure_permissions(code: str) -> tuple[str, ...]:
    if code in EXTRAS:
        return (_source_spec(EXTRAS[code].source)[0],)
    return CARDS[code].permissions()


def table_permissions(code: str) -> tuple[str, ...]:
    return (_source_spec(TABLES[code].source)[0],)


def available(auth: Authorized) -> list[Report]:
    roles = {g.role_code for g in auth.principal.grants}
    return [r for r in REPORTS if r.audience & roles]


# --- Rendu --------------------------------------------------------------------------------------------


def _source_line(name: str | None) -> str:
    if name is None:
        return "aucune (méthode à valider)"
    permission, route, _ = _source_spec(name)
    return f"{route} ({permission})"


def _figure(ctx: ReportContext, code: str) -> ReportFigure:
    if code in CARDS:
        out = _card(ctx, CARDS[code])
        return ReportFigure(**out.model_dump(exclude={"objective", "comparable"}))
    extra = EXTRAS[code]
    _, route, period = _source_spec(extra.source)
    figure = extra.read(ctx.source(extra.source))
    return ReportFigure(
        code=extra.code,
        title=extra.title,
        module=extra.module,
        status=figure.status,
        value=figure.value,
        unit=figure.unit,
        digits=figure.digits,
        detail=figure.detail,
        definition=extra.definition,
        source=f"{route} → {extra.field}",
        period=extra.period or period,
        link=extra.link,
    )


def _table(ctx: ReportContext, code: str) -> ReportTable:
    table = TABLES[code]
    _, route, period = _source_spec(table.source)
    rows = table.rows(ctx, ctx.source(table.source))
    return ReportTable(
        code=table.code,
        title=table.title,
        definition=table.definition,
        source=f"{route} → {table.field}",
        period=table.period or period,
        columns=list(table.columns),
        rows=[[_text(cell) for cell in row] for row in rows[:ROW_LIMIT]],
        truncated=len(rows) > ROW_LIMIT,
        limits=list(table.limits),
    )


def _sites(auth: Authorized, site: Site | None) -> list[ReportSite]:
    if site is not None:
        return [ReportSite(site_id=site.site_id, code=site.code, name=site.name)]
    query = select(Site).where(Site.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(Site.site_id.in_(auth.scope.site_ids))
    return [
        ReportSite(site_id=s.site_id, code=s.code, name=s.name)
        for s in auth.db.scalars(query.order_by(Site.code))
    ]


def report(auth: Authorized, *, code: ReportCode | None, site_id: uuid.UUID | None, days: int) -> ReportOut:
    if days not in PERIODS:
        raise AppError("VALIDATION_ERROR", details=[{"field": "period_days", "type": "not_allowed"}])
    site = None
    if site_id is not None:
        site = site_in_scope(auth.db, auth.scope, site_id)
        if site is None:
            raise AppError("NOT_FOUND")
    offered = available(auth)
    if code is not None and code not in {r.code for r in offered}:
        # Rapport d'un autre public : même réponse qu'une ressource absente.
        raise AppError("NOT_FOUND")
    chosen = BY_REPORT[code] if code is not None else (offered[0] if offered else None)
    end = _cutoff(auth.clock.now())
    start = end - timedelta(days=days)
    ctx = ReportContext(auth, site_id, days, start, end)
    sections: list[ReportSection] = []
    hidden = 0
    hidden_sections: list[str] = []
    for section in chosen.sections if chosen else ():
        figures: list[ReportFigure] = []
        tables: list[ReportTable] = []
        sources: list[str] = []

        def readable(permissions: tuple[str, ...]) -> bool:
            return all(ctx.reads(p) for p in permissions)

        for figure_code in section.figures:
            if not readable(figure_permissions(figure_code)):
                hidden += 1
                continue
            figures.append(_figure(ctx, figure_code))
            name = EXTRAS[figure_code].source if figure_code in EXTRAS else CARDS[figure_code].source
            sources.append(_source_line(name))
        for table_code in section.tables:
            if not readable(table_permissions(table_code)):
                hidden += 1
                continue
            tables.append(_table(ctx, table_code))
            sources.append(_source_line(TABLES[table_code].source))
        if not figures and not tables:
            hidden_sections.append(section.title)
            continue
        sections.append(
            ReportSection(
                code=section.code,
                title=section.title,
                module=section.module,
                figures=figures,
                tables=tables,
                sources=list(dict.fromkeys(sources)),
                limits=list(section.limits),
            )
        )
    return ReportOut(
        available=[ReportSummary(code=r.code, title=r.title) for r in offered],
        report=chosen.code if chosen else None,
        title=chosen.title if chosen else None,
        site_id=site_id,
        sites=_sites(auth, site),
        period_days=days,
        period_start=start,
        period_end=end,
        generated_at=auth.clock.now(),
        computed_by=COMPUTED_BY,
        sections=sections,
        hidden_items=hidden,
        hidden_sections=hidden_sections,
        limits=list(LIMITS + (chosen.limits if chosen else ())),
    )
