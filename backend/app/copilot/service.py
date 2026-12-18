"""Copilote MineFleet (FINAL99 P11-05) : socle déterministe en LECTURE SEULE (docs/AI_COPILOT.md).

Registre FERMÉ d'outils de consultation. Chaque question est un identifiant ; chaque section d'une réponse est
la lecture d'un service existant (cockpits, rapports, carburant, maintenance, dispatch, HSE, qualité) avec la
permission de l'écran d'origine et ses sites — exactement le mécanisme des rapports (`ReportContext`). Aucun
SQL propre, aucun recalcul : le copilote choisit des champs, les ordonne tels que le service les rend, et
remplit des gabarits de phrases. La permission `supervision.copilot.ask` n'ouvre aucune donnée.

La passerelle IA n'intervient qu'en option, si elle est activée et demandée : elle reformule des constats
sans identifiant (libellés fixes et totaux), et son texte est écarté s'il n'est pas fidèle (mécanisme de
`data_quality/summary.py`). L'explication calculée fait toujours foi.
"""

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select

from app.authz.dependencies import Authorized
from app.cockpits.service import PERIODS, SOURCES, _cutoff
from app.copilot.schemas import (
    COMPUTED_BY,
    CopilotAi,
    CopilotAnswer,
    CopilotCatalog,
    CopilotQuestion,
    CopilotQuestionPart,
    CopilotRecommendation,
    QuestionCode,
)
from app.core.ai_gateway import GatewayUnavailable, complete
from app.core.config import Settings
from app.core.errors import AppError
from app.core.http import PageParams
from app.organization.contracts import site_in_scope
from app.organization.models import Site
from app.reports.schemas import ItemPeriod, ReportFigure, ReportSection, ReportTable
from app.reports.service import (
    EXTRA_SOURCES,
    ROW_LIMIT,
    ReportContext,
    _figure,
    _sites,
    _text,
    figure_permissions,
)
from app.reports.service import (
    _table as _report_table,
)

TOP_VEHICLES = 10  # engins recopiés au plus pour « les plus coûteux » (ordre du service)
DUES_READ = 100  # échéances préventives lues au plus ; `truncated` le signale
NOT_AUTHORIZED = "Non autorisé pour ce périmètre."


# --- Sources propres au copilote (en plus de celles des cockpits et des rapports) ---------------------


@dataclass(frozen=True)
class OwnSource:
    permission: str
    route: str
    period: ItemPeriod
    read: Callable[["CopilotContext", Authorized], Any]


def _cycles(ctx: "CopilotContext", auth: Authorized) -> Any:
    from app.dispatch.cycle_statistics import cycle_statistics

    return cycle_statistics(auth, site_id=ctx.site_id, period_start=ctx.start, period_end=ctx.end)


def _preventive_dues(ctx: "CopilotContext", auth: Authorized) -> Any:
    from app.maintenance import preventive_evaluate

    return preventive_evaluate.list_site_dues(
        auth, ctx.site_id, ["DUE"], PageParams(page=1, page_size=DUES_READ)
    )


OWN_SOURCES: dict[str, OwnSource] = {
    "cycles": OwnSource("dispatch.indicators.read", "GET /dispatch-indicators/cycles", "PERIOD", _cycles),
    "preventive_dues": OwnSource(
        "maintenance.preventive.read", "GET /preventive-dues?status=DUE", "INSTANT", _preventive_dues
    ),
}


@dataclass
class CopilotContext(ReportContext):
    def source(self, name: str) -> Any:
        if name not in OWN_SOURCES:
            return super().source(name)
        if name not in self._cache:
            spec = OWN_SOURCES[name]
            self._cache[name] = spec.read(self, self.as_reader(spec.permission))
        return self._cache[name]


def source_spec(name: str) -> tuple[str, str, ItemPeriod]:
    """(permission, route, période) d'une source, quel que soit le module qui la déclare."""
    if name in OWN_SOURCES:
        own = OWN_SOURCES[name]
        return own.permission, own.route, own.period
    if name in EXTRA_SOURCES:
        extra = EXTRA_SOURCES[name]
        return extra.permission, extra.route, extra.period
    cockpit = SOURCES[name]
    return cockpit.permission, cockpit.route, cockpit.period


def _source_line(name: str) -> str:
    permission, route, _ = source_spec(name)
    return f"{route} ({permission})"


# --- Résultat d'une section ---------------------------------------------------------------------------


@dataclass
class Built:
    figures: list[ReportFigure] = field(default_factory=list)
    tables: list[ReportTable] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    limits: list[str] = field(default_factory=list)
    # Phrases de l'explication (peuvent nommer un engin ou un site : le compte les lit déjà).
    explanation: list[str] = field(default_factory=list)
    # Constats sans identifiant (libellés fixes, nombres) : seuls envoyés à la passerelle si elle est active.
    facts: list[str] = field(default_factory=list)
    recommendations: list[CopilotRecommendation] = field(default_factory=list)


def _table(
    code: str,
    title: str,
    definition: str,
    source: str,
    field_name: str,
    columns: Iterable[str],
    rows: list[list[Any]],
    limits: Iterable[str] = (),
    truncated: bool = False,
) -> ReportTable:
    _, route, period = source_spec(source)
    return ReportTable(
        code=code,
        title=title,
        definition=definition,
        source=f"{route} → {field_name}",
        period=period,
        columns=list(columns),
        rows=[[_text(cell) for cell in row] for row in rows[:ROW_LIMIT]],
        truncated=truncated or len(rows) > ROW_LIMIT,
        limits=list(limits),
    )


def _rec(code: str, text: str, link: str, basis: str) -> CopilotRecommendation:
    return CopilotRecommendation(code=code, text=text, link=link, basis=basis)


def _figures(ctx: CopilotContext, out: Built, codes: Iterable[str], source: str) -> dict[str, ReportFigure]:
    """Cartes des cockpits, rendues par la même fonction que les rapports (identiques au chiffre près)."""
    found: dict[str, ReportFigure] = {}
    for code in codes:
        figure = _figure(ctx, code)
        out.figures.append(figure)
        found[code] = figure
    out.sources.append(_source_line(source))
    return found


def _num(value: Decimal | int | None) -> str:
    return "—" if value is None else str(value)


# --- Outils -------------------------------------------------------------------------------------------


def _costliest(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(ctx, out, ("OPERATING_COST",), "costs")
    data = ctx.source("costs")
    costed = [v for v in data.vehicles if v.total is not None]
    uncosted = len(data.vehicles) - len(costed)
    top = costed[:TOP_VEHICLES]
    out.tables.append(
        _table(
            "COSTLIEST_VEHICLES",
            "Engins au coût complet le plus élevé",
            f"Les {TOP_VEHICLES} premiers engins au coût complet connu, dans l'ordre du service "
            "(coût total décroissant).",
            "costs",
            "vehicles[]",
            (
                "Engin",
                "Site",
                "Coût complet",
                "Devise",
                "Statut",
                "Éléments manquants",
                "Coût par km",
                "Coût par heure",
                "Coût par tonne",
            ),
            [
                [
                    v.fleet_number,
                    ctx.site_code(v.site_id),
                    v.total,
                    v.currency,
                    v.total_status,
                    ", ".join(v.missing) or None,
                    v.cost_per_km,
                    v.cost_per_hour,
                    v.cost_per_tonne,
                ]
                for v in top
            ],
            ("Statut PARTIAL : le montant est un minimum ; ESTIMATED : carburant et pneus estimés.",),
        )
    )
    currencies = {v.currency for v in costed if v.currency}
    if len(currencies) > 1:
        out.limits.append(
            "Plusieurs devises sans conversion : l'ordre ne compare pas des montants convertis."
        )
    out.limits.append("Coût complet : docs/LIVRAISON_COUT_COMPLET.md ; aucun chiffre inventé.")
    if top:
        first = top[0]
        minimum = " (minimum)" if first.total_status == "PARTIAL" else ""
        out.explanation.append(
            f"Engin au coût complet le plus élevé sur la période : {first.fleet_number}, "
            f"{first.total} {first.currency}{minimum}, statut {first.total_status}."
        )
    else:
        out.explanation.append("Aucun engin n'a de coût complet connu sur la période.")
    if uncosted:
        out.explanation.append(f"{uncosted} engin(s) sans coût complet calculable : non classé(s).")
    out.facts.append(f"engins au coût complet connu : {len(costed)}")
    out.facts.append(f"engins sans coût complet calculable : {uncosted}")
    if any(v.missing for v in data.vehicles):
        out.recommendations.append(
            _rec(
                "COMPLETE_COST_INPUTS",
                "Compléter les éléments manquants signalés (prix d'achat, taux horaire, sorties non "
                "valorisées).",
                "/couts",
                "docs/LIVRAISON_COUT_COMPLET.md : un élément manquant est listé, jamais estimé.",
            )
        )
    if top:
        out.recommendations.append(
            _rec(
                "REVIEW_COST_HISTORY",
                "Consulter l'évolution mensuelle des engins en tête du classement.",
                "/couts",
                "Écran Coût complet : historique mensuel par engin (GET /costs/vehicles/{id}/history).",
            )
        )
    return out


def _productive_site(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(ctx, out, ("PRODUCTIVITY",), "reliability")
    out.sources.append(_source_line("dispatch"))
    sites = list(
        ctx.auth.db.scalars(select(Site).where(Site.tenant_id == ctx.auth.tenant_id).order_by(Site.code))
    )
    if ctx.site_id is not None:
        sites = [s for s in sites if s.site_id == ctx.site_id]
    readings: list[tuple[Site, ReportFigure, ReportFigure]] = []
    for site in sites:
        one = CopilotContext(ctx.auth, site.site_id, ctx.days, ctx.start, ctx.end)
        if not all(one.reads(p) for p in figure_permissions("PRODUCTIVITY")):
            continue
        readings.append((site, _figure(one, "PRODUCTIVITY"), _figure(one, "MEASURED_TONNAGE")))
    comparable = sorted(
        (r for r in readings if r[1].status == "OK" and r[1].value is not None),
        key=lambda r: (-(r[1].value or 0), r[0].code),
    )
    others = [r for r in readings if r not in comparable]
    out.tables.append(
        _table(
            "PRODUCTIVITY_BY_SITE",
            "Productivité par site",
            "Carte « Productivité » du cockpit lue site par site (tonnage mesuré / heures moteur) ; sites "
            "comparables d'abord, par valeur décroissante.",
            "reliability",
            "totals.tonnes_per_operating_hour (par site)",
            ("Site", "Statut", "Productivité (t/h)", "Tonnage mesuré (t)", "Détail"),
            [
                [site.code, prod.status, prod.value, tonnage.value, prod.detail]
                for site, prod, tonnage in comparable + others
            ],
            ("Tonnage mesuré seulement (pesées valides) ; le GPS ne prouve pas une charge.",),
        )
    )
    if comparable:
        site, prod, _ = comparable[0]
        out.explanation.append(
            f"Site le plus productif sur la période : {site.code}, {prod.value} t/h, "
            f"sur {len(comparable)} site(s) comparable(s)."
        )
        out.facts.append(f"productivité la plus élevée : {prod.value} t/h")
    else:
        out.explanation.append(
            "Aucun site comparable : pesées valides ou relevés d'horamètre insuffisants sur la période."
        )
    if others:
        out.explanation.append(f"{len(others)} site(s) sans productivité calculable : non classé(s).")
    out.facts.append(f"sites comparables : {len(comparable)}")
    out.facts.append(f"sites sans productivité calculable : {len(others)}")
    out.limits.append("Seuls les sites lisibles à la fois en fiabilité et en indicateurs dispatch sont lus.")
    out.recommendations.append(
        _rec(
            "COMPARE_SITE_OBJECTIVES",
            "Comparer la productivité de chaque site à son objectif dans le cockpit, site choisi.",
            "/cockpits",
            "docs/COCKPITS.md : objectifs de site évalués seulement sur une valeur exacte.",
        )
    )
    return out


def _abnormal_fuel(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(ctx, out, ("FUEL_OPEN_ANOMALIES",), "fuel")
    analysis = ctx.source("fuel_analysis")
    out.sources.append(_source_line("fuel_analysis"))
    flagged = [v for v in analysis["vehicles"] if v["deviation_count"] > 0]
    assessed = sum(1 for v in analysis["vehicles"] if v["intervals_assessed"] > 0)
    insufficient = sum(
        1 for v in analysis["vehicles"] if v["intervals_in_period"] > 0 and v["intervals_assessed"] == 0
    )

    def latest(v: dict[str, Any], key: str) -> Any:
        return (v["latest"] or {}).get(key)

    out.tables.append(
        _table(
            "FUEL_VEHICLE_DEVIATIONS",
            "Engins à consommation anormale",
            "Engins ayant au moins une période entre pleins complets hors de leur propre historique "
            "(médiane et écart absolu médian, score robuste), dans l'ordre de l'analyse carburant.",
            "fuel_analysis",
            "analysis.vehicles[] (deviation_count > 0)",
            (
                "Engin",
                "Site",
                "Litres sur la période",
                "Pleins",
                "Compteur",
                "Périodes évaluées",
                "Écarts",
                "Dernier statut",
                "Dernier score",
                "Médiane de l'historique",
            ),
            [
                [
                    v["vehicle_fleet_number"],
                    ctx.site_code(v["site_id"]),
                    v["liters"],
                    v["fill_count"],
                    v["meter_kind"],
                    v["intervals_assessed"],
                    v["deviation_count"],
                    latest(v, "status"),
                    latest(v, "score"),
                    latest(v, "median"),
                ]
                for v in flagged
            ],
            ("Un écart est une anomalie à vérifier, pas une cause ; il ne désigne aucun conducteur.",),
            truncated=analysis["vehicles_total"] > len(analysis["vehicles"]),
        )
    )
    out.tables.append(_report_table(ctx, "FUEL_SITE_DEVIATIONS"))
    out.limits.append("Seuils de travail, non validés par un exploitant (docs/FUEL_INVENTORY.md).")
    out.explanation.append(
        f"{len(flagged)} engin(s) avec au moins un écart de consommation sur {assessed} engin(s) évalué(s)."
    )
    if insufficient:
        out.explanation.append(
            f"{insufficient} engin(s) à historique insuffisant : aucune conclusion possible."
        )
    out.facts.append(f"engins avec écart de consommation : {len(flagged)}")
    out.facts.append(f"engins évalués : {assessed}")
    out.facts.append(f"engins à historique insuffisant : {insufficient}")
    if flagged:
        out.recommendations.append(
            _rec(
                "REVIEW_CONSUMPTION",
                "Examiner la fiche de consommation des engins signalés et enregistrer une revue "
                "(expliqué ou à corriger).",
                "/carburant",
                "Revue de consommation (POST /fuel/issues/{id}/consumption-reviews) ; un écart n'est pas "
                "une faute.",
            )
        )
    return out


def _dues(ctx: CopilotContext) -> Built:
    out = Built()
    page = ctx.source("preventive_dues")
    out.sources.append(_source_line("preventive_dues"))
    out.tables.append(
        _table(
            "PREVENTIVE_DUES",
            "Échéances préventives atteintes",
            "Échéances au statut « due » (aucun OT planifié), lues dans l'écran Échéances préventives.",
            "preventive_dues",
            "items[] (status = DUE)",
            ("Engin", "Site", "Plan", "Déclencheur", "Échéance (date)", "Échéance (compteur)", "Évaluée le"),
            [
                [
                    d.fleet_number,
                    ctx.site_code(d.site_id),
                    d.plan_code,
                    d.trigger_kind,
                    d.due_on,
                    d.due_meter,
                    d.evaluated_at,
                ]
                for d in page.items
            ],
            (
                "Échéances enregistrées lors de la dernière évaluation (colonne « évaluée le ») : une "
                "échéance non encore évaluée n'apparaît pas.",
            ),
            truncated=page.total > len(page.items),
        )
    )
    out.explanation.append(f"{page.total} échéance(s) préventive(s) atteinte(s) sans OT planifié.")
    out.facts.append(f"échéances préventives atteintes sans OT planifié : {page.total}")
    if page.total:
        out.recommendations.append(
            _rec(
                "PLAN_PREVENTIVE_WORK_ORDER",
                "Planifier l'ordre de travail préventif des échéances atteintes.",
                "/atelier",
                "Échéances préventives : aucun OT n'est créé automatiquement, l'atelier planifie.",
            )
        )
    return out


def _open_work(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(ctx, out, ("TECHNICAL_AVAILABILITY",), "reliability")
    data = ctx.source("reliability")
    busy = [v for v in data.vehicles if v.open_work_orders > 0]
    out.tables.append(
        _table(
            "VEHICLES_WITH_OPEN_WORK_ORDERS",
            "Engins avec ordres de travail ouverts",
            "Engins dont au moins un ordre de travail n'est ni clôturé ni annulé, dans l'ordre de la "
            "fiabilité.",
            "reliability",
            "vehicles[] (open_work_orders > 0)",
            ("Engin", "Site", "Statut", "OT ouverts", "Pannes", "Immobilisation (h)", "Disponibilité (%)"),
            [
                [
                    v.fleet_number,
                    ctx.site_code(v.site_id),
                    v.vehicle_status,
                    v.open_work_orders,
                    v.failures,
                    v.downtime_hours,
                    v.availability_percent,
                ]
                for v in busy
            ],
            ("Selon les ordres de travail saisis (docs/LIVRAISON_FIABILITE.md).",),
        )
    )
    out.explanation.append(f"{len(busy)} engin(s) avec au moins un ordre de travail ouvert.")
    out.facts.append(f"engins avec ordre de travail ouvert : {len(busy)}")
    if busy:
        out.recommendations.append(
            _rec(
                "FOLLOW_OPEN_WORK_ORDERS",
                "Suivre l'avancement des ordres de travail ouverts jusqu'à la remise en service.",
                "/atelier",
                "Atelier : cycle de vie des ordres de travail (validation, progression, clôture).",
            )
        )
    return out


def _rotations(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(ctx, out, ("CYCLE_TIME",), "dispatch")
    stats = ctx.source("cycles")
    out.sources.append(_source_line("cycles"))
    out.tables.append(
        _table(
            "CYCLE_ROUTES",
            "Temps de rotation par trajet",
            f"Médiane et quartiles des rotations terminées par trajet (au moins {stats.minimum_rotations} "
            "rotations), et rotations inhabituelles (règle de Tukey et 1,5 fois la médiane).",
            "cycles",
            "routes[]",
            (
                "Site",
                "Départ",
                "Arrivée",
                "Rotations",
                "Médiane (s)",
                "1er quartile (s)",
                "3e quartile (s)",
                "Rotations inhabituelles",
            ),
            [
                [
                    ctx.site_code(r.site_id),
                    r.origin_name,
                    r.destination_name,
                    r.rotations,
                    r.median_seconds,
                    r.lower_quartile_seconds,
                    r.upper_quartile_seconds,
                    r.unusual_rotations,
                ]
                for r in stats.routes
            ],
        )
    )
    out.tables.append(
        _table(
            "UNUSUAL_ROTATIONS",
            "Rotations inhabituelles et durée de leurs étapes",
            "Rotations les plus éloignées de la médiane de leur trajet, avec la durée des étapes saisies.",
            "cycles",
            "unusual[]",
            (
                "Site",
                "Départ",
                "Arrivée",
                "Déchargée le",
                "Durée (s)",
                "Médiane du trajet (s)",
                "Chargement (s)",
                "Trajet (s)",
                "Déchargement (s)",
            ),
            [
                [
                    ctx.site_code(u.site_id),
                    u.origin_name,
                    u.destination_name,
                    u.unloaded_at,
                    u.duration_seconds,
                    u.median_seconds,
                    u.loading_seconds,
                    u.haul_seconds,
                    u.unloading_seconds,
                ]
                for u in stats.unusual
            ],
            ("Liste limitée aux plus éloignées de la médiane ; le total est donné dans l'explication.",),
            truncated=stats.unusual_total > len(stats.unusual),
        )
    )
    measured = sum(1 for r in stats.routes if r.median_seconds is not None)
    out.explanation.append(
        f"{stats.unusual_total} rotation(s) inhabituelle(s) sur {measured} trajet(s) ayant assez de "
        "rotations pour une durée habituelle."
    )
    out.explanation.append(
        "Le service ne calcule aucune cause : il donne seulement la durée des étapes saisies (chargement, "
        "trajet, déchargement) de chaque rotation inhabituelle."
    )
    if stats.excluded_short:
        out.explanation.append(
            f"{stats.excluded_short} rotation(s) trop courte(s) pour être plausible(s), écartée(s) du calcul."
        )
    out.facts.append(f"rotations inhabituelles : {stats.unusual_total}")
    out.facts.append(f"trajets avec durée habituelle : {measured}")
    out.facts.append(f"rotations trop courtes écartées : {stats.excluded_short}")
    out.limits.append("Statistique descriptive, sans prédiction ; aucun conducteur n'est nommé.")
    if stats.unusual_total:
        out.recommendations.append(
            _rec(
                "EXAMINE_UNUSUAL_ROTATIONS",
                "Examiner les rotations inhabituelles et l'étape la plus longue de chacune.",
                "/indicateurs",
                "Temps de rotation par trajet (P06-A) : une rotation inhabituelle est un fait à examiner.",
            )
        )
    if stats.excluded_short:
        out.recommendations.append(
            _rec(
                "CHECK_SHORT_ROTATIONS",
                "Vérifier les horodatages des rotations trop courtes.",
                "/missions",
                "Durée minimale de rotation paramétrée (rotation_min_cycle).",
            )
        )
    return out


def _hse(ctx: CopilotContext) -> Built:
    out = Built()
    _figures(
        ctx,
        out,
        (
            "HSE_OPEN_INCIDENTS",
            "HSE_OVERDUE_ACTIONS",
            "HSE_LOST_TIME",
            "HSE_INCIDENTS",
            "HSE_FAILED_INSPECTIONS",
        ),
        "hse",
    )
    s = ctx.source("hse")
    out.tables.append(
        _table(
            "HSE_BY_SEVERITY",
            "Incidents de la période par gravité",
            "Incidents survenus dans les N derniers jours, hors annulés, par gravité.",
            "hse",
            "by_severity",
            ("Gravité", "Incidents"),
            [[severity, count] for severity, count in sorted(s.by_severity.items())],
        )
    )
    out.limits.append(
        "Comptages seulement : ni nom, ni description ; aucun taux (heures travaillées non saisies)."
    )
    out.explanation.append(
        f"{s.open_incidents} incident(s) non clôturé(s) ; {s.overdue_actions} action(s) corrective(s) en "
        f"retard sur {s.open_actions} ouverte(s) ; {s.failed_inspections} inspection(s) non conforme(s) "
        f"sur {s.inspections}."
    )
    out.facts.append(f"incidents non clôturés : {s.open_incidents}")
    out.facts.append(f"actions correctives en retard : {s.overdue_actions}")
    out.facts.append(f"actions correctives ouvertes : {s.open_actions}")
    out.facts.append(f"inspections non conformes : {s.failed_inspections}")
    if s.overdue_actions:
        out.recommendations.append(
            _rec(
                "FOLLOW_OVERDUE_ACTIONS",
                "Relancer les responsables des actions correctives en retard, puis les vérifier.",
                "/hse",
                "Actions correctives HSE : échéance dépassée et action non vérifiée.",
            )
        )
    if s.open_incidents:
        out.recommendations.append(
            _rec(
                "CLOSE_OPEN_INCIDENTS",
                "Poursuivre l'instruction des incidents ouverts jusqu'à leur clôture.",
                "/hse",
                "Cycle de vie d'un incident HSE (déclaration, enquête, clôture).",
            )
        )
    if s.failed_inspections:
        out.recommendations.append(
            _rec(
                "TREAT_FAILED_INSPECTIONS",
                "Traiter les non-conformités relevées lors des inspections.",
                "/hse/inspections",
                "Inspections HSE : une inspection non conforme appelle une action corrective.",
            )
        )
    return out


def _quality(ctx: CopilotContext) -> Built:
    from app.data_quality.summary import LABELS, facts

    out = Built()
    _figures(ctx, out, ("DATA_QUALITY_FINDINGS",), "quality")
    report = ctx.source("quality")
    found = [c for c in report.checks if c.status == "TO_REVIEW"]
    out.tables.append(
        _table(
            "QUALITY_FINDINGS",
            "Contrôles avec des données à vérifier",
            "Contrôles de qualité exécutés ayant au moins un constat, dans l'ordre du rapport de qualité.",
            "quality",
            "checks[] (status = TO_REVIEW)",
            ("Contrôle", "Libellé", "Domaine", "Examinés", "À vérifier"),
            [[c.code, LABELS[c.code], c.domain, c.examined, c.to_review] for c in found],
            ("Totaux seulement, sans exemple ni référence ; un constat est à vérifier, pas une faute.",),
        )
    )
    lines = facts(report)
    out.explanation.extend(f"{line[0].upper()}{line[1:]}." for line in lines)
    out.facts.extend(lines)
    out.limits.append(
        "Contrôles non exécutés faute de droit sur leur module : jamais présentés comme conformes."
    )
    if found:
        out.recommendations.append(
            _rec(
                "REVIEW_QUALITY_FINDINGS",
                "Ouvrir les constats dans Qualité des données et les traiter un par un.",
                "/qualite-donnees",
                "docs/DATA_QUALITY.md : un constat est à vérifier, pas une faute.",
            )
        )
    return out


def _contracts(ctx: CopilotContext) -> Built:
    out = Built()
    out.figures.append(_figure(ctx, "CONTRACT_MARGIN"))
    out.sources.append("aucune (méthode à valider)")
    out.explanation.append(
        "Méthode de répartition des coûts entre contrats non validée : aucun chiffre de rentabilité par "
        "contrat n'est produit et aucun contrat n'est désigné comme déficitaire."
    )
    out.facts.append("méthode de répartition des coûts entre contrats non validée, aucun chiffre")
    out.limits.append(
        "Marge par contrat : méthode de répartition non validée (docs/REPARTITION_COUTS_CONTRATS.md)."
    )
    out.recommendations.append(
        _rec(
            "VALIDATE_ALLOCATION_METHOD",
            "Faire choisir et valider par écrit une méthode de répartition des coûts entre contrats.",
            "/couts",
            "docs/REPARTITION_COUTS_CONTRATS.md : aucune méthode n'est approuvée.",
        )
    )
    out.recommendations.append(
        _rec(
            "SEE_SITE_MARGIN",
            "La marge par site (contribution sur coûts directs) reste consultable dans le cockpit Finance.",
            "/cockpits",
            "docs/COCKPITS.md : carte « Marge sur coût complet ».",
        )
    )
    return out


# --- Registre fermé -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    code: str
    title: str
    module: str
    # Toutes exigées sur le site choisi (sinon la section est masquée, comme dans les rapports).
    permissions: tuple[str, ...]
    route: str
    build: Callable[[CopilotContext], Built]


@dataclass(frozen=True)
class Tool:
    code: QuestionCode
    title: str
    description: str
    parts: tuple[Part, ...]


def _perm(source: str) -> str:
    return source_spec(source)[0]


TOOLS: tuple[Tool, ...] = (
    Tool(
        "COSTLIEST_VEHICLES",
        "Quels engins coûtent le plus cher ?",
        "Coût complet par engin (carburant, pièces, main-d'œuvre, pneus) sur la période, dans l'ordre du "
        "service.",
        (Part("COST", "Coût complet", "finance", (_perm("costs"),), "GET /costs/vehicles", _costliest),),
    ),
    Tool(
        "MOST_PRODUCTIVE_SITE",
        "Quel site est le plus productif ?",
        "Carte « Productivité » des cockpits (tonnage mesuré / heures moteur), lue site par site.",
        (
            Part(
                "PRODUCTIVITY",
                "Productivité par site",
                "maintenance",
                figure_permissions("PRODUCTIVITY"),
                "GET /maintenance/reliability + GET /dispatch-indicators",
                _productive_site,
            ),
        ),
    ),
    Tool(
        "ABNORMAL_FUEL_CONSUMPTION",
        "Quels engins ont une consommation anormale ?",
        "Analyse carburant P9-13 : écarts de chaque engin par rapport à son propre historique.",
        (
            Part(
                "FUEL",
                "Écarts de consommation",
                "carburant",
                (_perm("fuel_analysis"),),
                "GET /fuel/dashboard?analysis=true",
                _abnormal_fuel,
            ),
        ),
    ),
    Tool(
        "EQUIPMENT_NEEDING_INTERVENTION",
        "Quels équipements nécessitent une intervention ?",
        "Échéances préventives atteintes sans OT planifié, et engins avec ordres de travail ouverts.",
        (
            Part(
                "PREVENTIVE",
                "Échéances préventives",
                "maintenance",
                (_perm("preventive_dues"),),
                "GET /preventive-dues?status=DUE",
                _dues,
            ),
            Part(
                "WORK_ORDERS",
                "Ordres de travail ouverts",
                "maintenance",
                (_perm("reliability"),),
                "GET /maintenance/reliability",
                _open_work,
            ),
        ),
    ),
    Tool(
        "ROTATION_SLOWDOWN",
        "Pourquoi les rotations ralentissent-elles ?",
        "Temps de rotation et rotations inhabituelles par trajet, avec la durée de leurs étapes ; aucune "
        "cause n'est calculée.",
        (
            Part(
                "CYCLES",
                "Temps de rotation",
                "dispatch",
                (_perm("cycles"),),
                "GET /dispatch-indicators/cycles",
                _rotations,
            ),
        ),
    ),
    Tool(
        "HSE_FOLLOW_UP",
        "Quels incidents HSE faut-il suivre ?",
        "Incidents non clôturés, actions correctives en retard et inspections non conformes (comptages).",
        (Part("HSE", "Suivi HSE", "hse", (_perm("hse"),), "GET /hse/summary", _hse),),
    ),
    Tool(
        "DATA_INCONSISTENCIES",
        "Quelles données sont incohérentes ?",
        "Contrôles de qualité des données ayant au moins un constat à vérifier.",
        (
            Part(
                "QUALITY",
                "Qualité des données",
                "qualité",
                (_perm("quality"),),
                "GET /data-quality/report",
                _quality,
            ),
        ),
    ),
    Tool(
        "LOSS_MAKING_CONTRACTS",
        "Quels contrats sont déficitaires ?",
        "Exige une méthode de répartition des coûts entre contrats : aucune n'est validée, aucun chiffre.",
        (
            Part(
                "CONTRACT_MARGIN",
                "Marge par contrat",
                "finance",
                figure_permissions("CONTRACT_MARGIN"),
                "aucune (méthode à valider)",
                _contracts,
            ),
        ),
    ),
)
BY_QUESTION = {t.code: t for t in TOOLS}

LIMITS = (
    "Questions d'un registre fermé : aucun texte libre n'est interprété, aucune requête n'est composée.",
    "Périodes de 7, 30 ou 90 jours arrêtées aux 5 minutes rondes, comme les cockpits et les rapports.",
    "Chaque section n'est lue qu'avec la permission de son écran d'origine, sur le site choisi.",
    "Une valeur absente reste absente (jamais zéro) ; une méthode non validée ne produit aucun chiffre.",
)


# --- Passerelle IA (point d'extension, coupé par défaut) ----------------------------------------------


def _prompt(title: str, days: int, lines: list[str]) -> str:
    return (
        "Tu rédiges en français une réponse de 80 mots au plus, en phrases simples, pour un responsable de "
        "flotte minière. Utilise uniquement les constats ci-dessous. N'ajoute aucun chiffre, aucune cause, "
        "aucun pourcentage et aucune recommandation.\n"
        f"Question : {title}\nPériode : {days} derniers jours.\nConstats :\n"
        + "\n".join(f"- {line}" for line in lines)
    )


def ai_state(settings: Settings) -> CopilotAi:
    if not settings.ai_gateway_enabled:
        return CopilotAi(available=False, reason="DISABLED")
    return CopilotAi(available=True, reason="NOT_REQUESTED")


def explain_with_ai(settings: Settings, answer: CopilotAnswer, lines: list[str]) -> CopilotAi:
    """Reformulation facultative des constats sans identifiant ; écartée si un nombre n'en vient pas."""
    from app.data_quality.summary import is_faithful

    if not settings.ai_gateway_enabled:
        return CopilotAi(available=False, reason="DISABLED")
    if not lines:
        return CopilotAi(available=False, reason="REFUSED")
    try:
        result = complete(settings, _prompt(answer.title, answer.period_days, lines))
    except GatewayUnavailable as exc:
        return CopilotAi(available=False, reason=exc.reason)
    if not is_faithful(result.text, f"{answer.period_days} " + "\n".join(lines)):
        return CopilotAi(available=False, reason="UNFAITHFUL")
    return CopilotAi(available=True, reason=None, text=result.text, model=result.model)


# --- Lecture ------------------------------------------------------------------------------------------


def ask(
    auth: Authorized, *, question: QuestionCode, site_id: uuid.UUID | None, days: int, settings: Settings
) -> tuple[CopilotAnswer, list[str]]:
    """Réponse calculée et constats sans identifiant (pour la passerelle, si elle est demandée)."""
    if days not in PERIODS:
        raise AppError("VALIDATION_ERROR", details=[{"field": "period_days", "type": "not_allowed"}])
    site = None
    if site_id is not None:
        site = site_in_scope(auth.db, auth.scope, site_id)
        if site is None:
            raise AppError("NOT_FOUND")
    tool = BY_QUESTION[question]
    end = _cutoff(auth.clock.now())
    start = end - timedelta(days=days)
    ctx = CopilotContext(auth, site_id, days, start, end)
    sections: list[ReportSection] = []
    hidden_sections: list[str] = []
    explanation: list[str] = []
    recommendations: list[CopilotRecommendation] = []
    limits: list[str] = list(LIMITS)
    lines: list[str] = []
    for part in tool.parts:
        if not all(ctx.reads(p) for p in part.permissions):
            hidden_sections.append(part.title)
            continue
        built = part.build(ctx)
        sections.append(
            ReportSection(
                code=part.code,
                title=part.title,
                module=part.module,
                figures=built.figures,
                tables=built.tables,
                sources=list(dict.fromkeys(built.sources)),
                limits=built.limits,
            )
        )
        explanation.extend(built.explanation)
        recommendations.extend(built.recommendations)
        lines.extend(built.facts)
    if not sections:
        status = "NOT_AUTHORIZED"
        explanation = [NOT_AUTHORIZED]
    elif question == "LOSS_MAKING_CONTRACTS":
        status = "METHOD_NOT_VALIDATED"
    else:
        status = "ANSWERED"
    if hidden_sections and sections:
        explanation.append(f"{len(hidden_sections)} section(s) non lue(s) : {NOT_AUTHORIZED.lower()}")
    answer = CopilotAnswer(
        question=tool.code,
        title=tool.title,
        status=status,
        site_id=site_id,
        sites=_sites(auth, site),
        period_days=days,
        period_start=start,
        period_end=end,
        generated_at=auth.clock.now(),
        computed_by=COMPUTED_BY,
        sections=sections,
        hidden_items=len(hidden_sections),
        hidden_sections=hidden_sections,
        explanation=explanation,
        recommendations=recommendations,
        limits=limits,
        ai=ai_state(settings),
    )
    return answer, lines


def catalog(auth: Authorized, settings: Settings) -> CopilotCatalog:
    end = _cutoff(auth.clock.now())
    ctx = CopilotContext(auth, None, 30, end - timedelta(days=30), end)
    return CopilotCatalog(
        questions=[
            CopilotQuestion(
                code=tool.code,
                title=tool.title,
                description=tool.description,
                parts=[
                    CopilotQuestionPart(title=p.title, permissions=list(p.permissions), route=p.route)
                    for p in tool.parts
                ],
                readable=any(all(ctx.reads(perm) for perm in p.permissions) for p in tool.parts),
            )
            for tool in TOOLS
        ],
        ai=ai_state(settings),
        computed_by=COMPUTED_BY,
    )
