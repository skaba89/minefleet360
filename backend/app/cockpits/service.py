"""Cockpits de direction par rôle (FINAL99 P9-23), en LECTURE SEULE (docs/COCKPITS.md).

Aucun calcul n'est refait ici : chaque carte lit la route ou le service du module d'origine, avec la
permission de ce module et ses sites ; le cockpit ne fait que choisir un champ et dire d'où il vient.
La permission de la route (`supervision.cockpit.read`) n'ouvre aucune donnée : une carte n'est rendue que si
le compte porte la (ou les) permission(s) de sa source sur le site choisi, et un cockpit que si le compte a
l'un des rôles de son public.
Une valeur absente reste absente (jamais zéro) ; une valeur minimale n'est jamais comparée à un objectif ; une
méthode non validée ne produit aucun chiffre.
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from app.authz.dependencies import Authorized
from app.authz.principal import PermissionScope, evaluate
from app.cockpits.schemas import CardOut, CardStatus, CockpitCode, CockpitOut, CockpitSummary, PeriodKind
from app.core.errors import AppError
from app.core.http import PageParams
from app.organization.contracts import site_in_scope
from app.site_objectives.schemas import IndicatorEvaluation

PERIODS = (7, 30, 90)
# Arrêté commun arrondi, comme l'accueil : deux lectures rapprochées portent sur la même période.
ROUND = timedelta(minutes=5)
_ONE = PageParams(page=1, page_size=1)
VEHICLE_STATES = ("AVAILABLE", "IN_MAINTENANCE", "IMMOBILIZED", "OUT_OF_SERVICE")


@dataclass(frozen=True)
class Figure:
    status: CardStatus
    detail: str
    value: Decimal | None = None
    unit: str | None = None
    digits: int = 1
    comparable: bool = False


def _exact(value: Decimal | int | float | str, unit: str, detail: str, digits: int = 1) -> Figure:
    return Figure("OK", detail, Decimal(str(value)), unit, digits, True)


def _none(detail: str) -> Figure:
    return Figure("NO_DATA", detail)


# --- Sources : une lecture par module, mise en cache pour la requête ----------------------------------


@dataclass
class Context:
    auth: Authorized
    site_id: uuid.UUID | None
    days: int
    start: datetime
    end: datetime
    _scopes: dict[str, PermissionScope | None] = field(default_factory=dict)
    _cache: dict[str, Any] = field(default_factory=dict)

    def scope(self, permission: str) -> PermissionScope | None:
        if permission not in self._scopes:
            self._scopes[permission] = evaluate(self.auth.principal, permission)
        return self._scopes[permission]

    def reads(self, permission: str) -> bool:
        scope = self.scope(permission)
        return scope is not None and (self.site_id is None or scope.covers_site(self.site_id))

    def as_reader(self, permission: str) -> Authorized:
        """Le compte tel que le voit la route d'origine : même permission, mêmes sites."""
        scope = self.scope(permission)
        assert scope is not None  # garanti par `reads` avant toute lecture
        return Authorized(self.auth.principal, scope, self.auth.db, self.auth.clock)

    def source(self, name: str) -> Any:
        if name not in self._cache:
            spec = SOURCES[name]
            self._cache[name] = spec.read(self, self.as_reader(spec.permission))
        return self._cache[name]


@dataclass(frozen=True)
class Source:
    permission: str
    route: str
    period: PeriodKind
    read: Callable[[Context, Authorized], Any]


def _fleet(ctx: Context, auth: Authorized) -> dict[str, int]:
    from app.fleet import service as fleet_service

    def count(status: str | None) -> int:
        _, total = fleet_service.list_vehicles(
            auth,
            _ONE,
            site_id=ctx.site_id,
            category_id=None,
            status=status,
            registration=None,
            fleet_number=None,
            include_retired=False,
        )
        return total

    return {"TOTAL": count(None), **{state: count(state) for state in VEHICLE_STATES}}


def _reliability(ctx: Context, auth: Authorized) -> Any:
    from app.maintenance.reliability import reliability

    return reliability(auth=auth, site_id=ctx.site_id, period_start=ctx.start, period_end=ctx.end)


def _dispatch(ctx: Context, auth: Authorized) -> Any:
    from app.dispatch import weighing

    return weighing.indicators(auth, site_id=ctx.site_id, period_start=ctx.start, period_end=ctx.end)


def _fuel(ctx: Context, auth: Authorized) -> Any:
    from app.fuel import dashboard

    return dashboard.fuel_dashboard(auth, site_id=ctx.site_id, from_at=ctx.start, to_at=ctx.end)


def _costs(ctx: Context, auth: Authorized) -> Any:
    from app.costs.router import list_vehicle_costs

    return list_vehicle_costs(auth=auth, site_id=ctx.site_id, period_start=ctx.start, period_end=ctx.end)


def _revenue(ctx: Context, auth: Authorized) -> Any:
    from app.finance.router import revenue_and_margin

    return revenue_and_margin(auth=auth, site_id=ctx.site_id, period_start=ctx.start, period_end=ctx.end)


def _hse(ctx: Context, auth: Authorized) -> Any:
    from app.hse import service as hse_service

    return hse_service.summary(auth, site_id=ctx.site_id, days=ctx.days)


def _quality(ctx: Context, auth: Authorized) -> Any:
    from app.data_quality import service as quality_service

    return quality_service.build_report(auth, site_id=ctx.site_id, period_days=ctx.days)


def _work_orders(ctx: Context, auth: Authorized) -> int:
    from app.maintenance import service as maintenance_service

    _, total = maintenance_service.list_work_orders(
        auth, _ONE, site_id=ctx.site_id, vehicle_id=None, status=None, open_only=True
    )
    return total


def _missions(ctx: Context, auth: Authorized) -> int:
    from app.dispatch import service as dispatch_service

    _, total = dispatch_service.list_missions(
        auth, _ONE, site_id=ctx.site_id, status=None, vehicle_id=None, open_only=True
    )
    return total


SOURCES: dict[str, Source] = {
    "fleet": Source("fleet.vehicle.read", "GET /vehicles?status=…", "INSTANT", _fleet),
    "reliability": Source(
        "maintenance.reliability.read", "GET /maintenance/reliability", "PERIOD", _reliability
    ),
    "dispatch": Source("dispatch.indicators.read", "GET /dispatch-indicators", "PERIOD", _dispatch),
    "fuel": Source("fuel.stock.read", "GET /fuel/dashboard", "PERIOD", _fuel),
    "costs": Source("cost.vehicle.read", "GET /costs/vehicles", "PERIOD", _costs),
    "revenue": Source("finance.revenue.read", "GET /finance/revenue", "PERIOD", _revenue),
    "hse": Source("hse.incident.read", "GET /hse/summary?days=N", "ROLLING", _hse),
    "quality": Source("supervision.quality.read", "GET /data-quality/report", "ROLLING", _quality),
    "work_orders": Source(
        "maintenance.work_order.read", "GET /work-orders?open_only=true", "INSTANT", _work_orders
    ),
    "missions": Source("dispatch.mission.read", "GET /missions?open_only=true", "INSTANT", _missions),
}


# --- Lecture d'un champ de la source ------------------------------------------------------------------


def _fleet_share(data: dict[str, int]) -> Figure:
    total = data["TOTAL"]
    if total == 0:
        return _none("Aucun véhicule dans le périmètre")
    if sum(data[s] for s in VEHICLE_STATES) != total:
        return _none("Répartition incohérente pendant la lecture : relancer")
    share = (Decimal(data["AVAILABLE"]) * 100 / total).quantize(Decimal("0.1"))
    return _exact(share, "%", f"{data['AVAILABLE']} disponible(s) sur {total} véhicule(s)")


def _reliability_field(
    name: str, unit: str, digits: int, detail: Callable[[Any], str], empty: str
) -> Callable[[Any], Figure]:
    def read(out: Any) -> Figure:
        value = getattr(out.totals, name)
        return _none(empty) if value is None else _exact(value, unit, detail(out.totals), digits)

    return read


def _productivity(out: Any) -> Figure:
    if not out.tonnage_visible:
        return _none("Tonnage non lisible sur ce périmètre")
    t = out.totals
    if t.tonnes_per_operating_hour is None:
        return _none("Pesées ou relevés d'horamètre insuffisants")
    return _exact(t.tonnes_per_operating_hour, "t/h", f"{t.measured_tonnes} t pesées, par heure moteur")


def _cycle(out: Any) -> Figure:
    timed = [r for r in out.rows if r.avg_cycle_seconds is not None]
    rotations = sum(r.rotations_completed for r in timed)
    if not rotations:
        return _none("Aucune rotation terminée")
    seconds = sum(Decimal(r.avg_cycle_seconds) * r.rotations_completed for r in timed)
    minutes = (seconds / rotations / 60).quantize(Decimal("0.01"))
    return _exact(minutes, "min", f"Moyenne pondérée de {rotations} rotation(s) terminée(s)", 0)


def _tonnage(out: Any) -> Figure:
    rotations = sum(r.measured_rotations for r in out.rows)
    if not rotations:
        return _none("Aucune rotation pesée")
    tonnes = (Decimal(sum(r.measured_net_kg for r in out.rows)) / 1000).quantize(Decimal("0.001"))
    pending = sum(r.pending_rotations for r in out.rows)
    detail = f"Pesées valides de {rotations} rotation(s)"
    return _exact(tonnes, "t", detail + (f" ; {pending} en attente, non comptée(s)" if pending else ""))


def _pending(out: Any) -> Figure:
    pending = sum(r.pending_rotations for r in out.rows)
    unweighed = sum(r.estimated_rotations + r.rotations_without_estimate for r in out.rows)
    return _exact(pending, "rotation(s)", f"{unweighed} rotation(s) livrée(s) sans aucune pesée", 0)


def _liters(name: str, empty: str, detail: str) -> Callable[[dict[str, Any]], Figure]:
    def read(out: dict[str, Any]) -> Figure:
        value = Decimal(out[name])
        return _none(empty) if value == 0 else _exact(value, "L", detail, 0)

    return read


def _count(name: str, unit: str, detail: str) -> Callable[[Any], Figure]:
    def read(out: Any) -> Figure:
        value = out[name] if isinstance(out, dict) else getattr(out, name)
        return _exact(value, unit, detail, 0)

    return read


def _money(items: list[tuple[Decimal | None, str | None, str]], empty: str) -> Figure:
    """Somme en une devise de (montant, devise, statut) ; statut partiel ou insuffisant : minimum."""
    currencies = {c for amount, c, _ in items if amount is not None and c}
    unvalued = any(s == "INSUFFICIENT" for _, _, s in items)
    if len(currencies) > 1:
        return Figure("PARTIAL", "Plusieurs devises, sans conversion")
    if not currencies:
        return _none("Montants constatés mais non valorisés" if unvalued else empty)
    (currency,) = currencies
    total = sum((a for a, c, _ in items if a is not None and c), Decimal("0"))
    if unvalued or any(s == "PARTIAL" for _, _, s in items):
        return Figure(
            "PARTIAL", "Minimum : certains montants ne sont pas valorisés", total, currency, 0, False
        )
    estimated = any(s == "ESTIMATED" for _, _, s in items)
    return _exact(total, currency, "Carburant et pneus estimés" if estimated else "Montants enregistrés", 0)


def _operating_cost(out: Any) -> Figure:
    return _money([(s.total, s.currency, s.total_status) for s in out.sites], "Aucune dépense enregistrée")


def _revenue_total(out: Any) -> Figure:
    return _money(
        [(c.amount, c.currency, c.status) for c in out.contracts], "Aucun revenu mesuré sur la période"
    )


def _site_margin(out: Any) -> Figure:
    sites = out.sites
    if not sites:
        return _none("Ni revenu ni coût sur la période")
    open_sites = [s for s in sites if s.margin is None or s.margin_status in ("PARTIAL", "INSUFFICIENT")]
    if open_sites:
        # Aucun chiffre : une marge bornée d'un seul côté additionnée à d'autres ne dirait plus rien.
        return Figure(
            "PARTIAL", f"Marge non arrêtée sur {len(open_sites)} site(s) : revenus ou coûts incomplets"
        )
    currencies = {s.currency for s in sites}
    if len(currencies) != 1 or None in currencies:
        return Figure("PARTIAL", "Plusieurs devises, sans conversion")
    total = sum((s.margin for s in sites if s.margin is not None), Decimal("0"))
    estimated = any(s.margin_status == "ESTIMATED" for s in sites)
    detail = "Coûts carburant et pneus estimés" if estimated else "Revenus et coûts complets"
    return _exact(total, str(next(iter(currencies))), detail, 0)


def _quality_findings(out: Any) -> Figure:
    run = [c for c in out.checks if c.status != "NO_DATA"]
    if not run:
        return _none("Rien à contrôler")
    review = sum(1 for c in run if c.status == "TO_REVIEW")
    return _exact(review, "contrôle(s)", f"Avec un constat, sur {len(run)} contrôle(s) exécuté(s)", 0)


# --- Catalogue ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Card:
    code: str
    title: str
    module: str
    source: str | None  # None : aucune lecture (méthode non validée)
    field: str
    read: Callable[[Any], Figure] | None
    definition: str
    link: str
    # Permissions supplémentaires exigées en plus de celle de la source (productivité : tonnage).
    also: tuple[str, ...] = ()
    objective: str | None = None
    # Carte sans source : permission qui la rend visible (celle du domaine dont elle relève).
    permission: str | None = None

    def permissions(self) -> tuple[str, ...]:
        own = SOURCES[self.source].permission if self.source else self.permission
        assert own is not None
        return (own, *self.also)


_WO = "selon les ordres de travail de la période"
CARDS: tuple[Card, ...] = (
    Card(
        "FLEET_AVAILABLE_SHARE",
        "Part du parc disponible",
        "flotte",
        "fleet",
        "AVAILABLE / total",
        _fleet_share,
        "Véhicules au statut « disponible » / véhicules non réformés, à l'instant de lecture.",
        "/vehicules",
    ),
    Card(
        "FLEET_IN_MAINTENANCE",
        "Véhicules à l'atelier",
        "flotte",
        "fleet",
        "IN_MAINTENANCE",
        lambda d: _exact(d["IN_MAINTENANCE"], "véhicule(s)", "Statut « en maintenance »", 0),
        "Véhicules au statut « en maintenance », à l'instant de lecture.",
        "/vehicules",
    ),
    Card(
        "FLEET_UNAVAILABLE",
        "Véhicules indisponibles",
        "flotte",
        "fleet",
        "IMMOBILIZED + OUT_OF_SERVICE",
        lambda d: _exact(
            d["IMMOBILIZED"] + d["OUT_OF_SERVICE"], "véhicule(s)", "Immobilisés ou hors service", 0
        ),
        "Véhicules immobilisés ou hors service, à l'instant de lecture.",
        "/vehicules",
    ),
    Card(
        "TECHNICAL_AVAILABILITY",
        "Disponibilité technique",
        "maintenance",
        "reliability",
        "totals.availability_percent",
        _reliability_field(
            "availability_percent",
            "%",
            1,
            lambda t: f"{t.vehicles} engin(s), {_WO}",
            "Aucun engin en service sur la période",
        ),
        "(Durée de service − immobilisation atelier) / durée de service, sur la période.",
        "/atelier/fiabilite",
        objective="TECHNICAL_AVAILABILITY",
    ),
    Card(
        "MTBF",
        "Temps moyen entre pannes",
        "maintenance",
        "reliability",
        "totals.mtbf_hours",
        _reliability_field(
            "mtbf_hours", "h", 0, lambda t: f"{t.failures} panne(s) signalée(s)", "Aucune panne signalée"
        ),
        "(Durée de service − immobilisation) / nombre de pannes, sur la période.",
        "/atelier/fiabilite",
        objective="MTBF",
    ),
    Card(
        "MTTR",
        "Délai de remise en service",
        "maintenance",
        "reliability",
        "totals.mttr_hours",
        _reliability_field(
            "mttr_hours", "h", 1, lambda t: "Du signalement à la clôture", "Aucune panne clôturée"
        ),
        "Moyenne (clôture − signalement) des pannes clôturées dans la période.",
        "/atelier/fiabilite",
        objective="MTTR",
    ),
    Card(
        "UTILIZATION",
        "Utilisation des engins",
        "maintenance",
        "reliability",
        "totals.utilization_percent",
        _reliability_field(
            "utilization_percent",
            "%",
            1,
            lambda t: f"Horamètre relevé sur {t.metered_vehicles} engin(s) sur {t.vehicles}",
            "Relevés d'horamètre insuffisants",
        ),
        "Heures moteur / temps disponible sur la plage des relevés.",
        "/atelier/fiabilite",
        objective="UTILIZATION",
    ),
    Card(
        "PRODUCTIVITY",
        "Productivité",
        "maintenance",
        "reliability",
        "totals.tonnes_per_operating_hour",
        _productivity,
        "Tonnage mesuré (pesées valides) / heures moteur, engins ayant les deux.",
        "/atelier/fiabilite",
        also=("dispatch.indicators.read",),
        objective="PRODUCTIVITY",
    ),
    Card(
        "OPEN_WORK_ORDERS",
        "Ordres de travail ouverts",
        "maintenance",
        "work_orders",
        "total",
        lambda n: _exact(n, "OT", "Non clôturés ni annulés", 0),
        "Ordres de travail non terminés, à l'instant de lecture.",
        "/atelier",
    ),
    Card(
        "OPEN_MISSIONS",
        "Missions ouvertes",
        "dispatch",
        "missions",
        "total",
        lambda n: _exact(n, "mission(s)", "Non terminées ni annulées", 0),
        "Missions non terminées, à l'instant de lecture.",
        "/missions",
    ),
    Card(
        "CYCLE_TIME",
        "Temps de rotation",
        "dispatch",
        "dispatch",
        "rows[].avg_cycle_seconds",
        _cycle,
        "Moyenne (déchargement − début du chargement) des rotations terminées, pondérée par matière.",
        "/indicateurs",
        objective="CYCLE_TIME",
    ),
    Card(
        "MEASURED_TONNAGE",
        "Tonnage mesuré",
        "dispatch",
        "dispatch",
        "Σ rows[].measured_net_kg",
        _tonnage,
        "Poids net des pesées valides des rotations terminées, à la date de déchargement ; jamais estimé.",
        "/indicateurs",
    ),
    Card(
        "PENDING_WEIGHINGS",
        "Rotations en attente de pesée",
        "dispatch",
        "dispatch",
        "Σ rows[].pending_rotations",
        _pending,
        "Rotations terminées dont la pesée dégradée attend son approbation.",
        "/pesees",
    ),
    Card(
        "FUEL_DISTRIBUTED",
        "Carburant distribué",
        "carburant",
        "fuel",
        "distributed_liters",
        _liters("distributed_liters", "Aucune sortie de cuve enregistrée", "Sorties de cuve approuvées"),
        "Sorties de carburant approuvées, à la date du mouvement de stock.",
        "/carburant",
        objective="FUEL_DISTRIBUTED",
    ),
    Card(
        "FUEL_RECEIVED",
        "Carburant reçu",
        "carburant",
        "fuel",
        "received_liters",
        _liters("received_liters", "Aucune réception enregistrée", "Réceptions et livraisons de commandes"),
        "Réceptions en cuve (directes et sur commande), à la date du mouvement.",
        "/carburant",
    ),
    Card(
        "FUEL_STOCKTAKE_VARIANCE",
        "Écart d'inventaire",
        "carburant",
        "fuel",
        "stocktake_variance_liters",
        lambda d: _exact(d["stocktake_variance_liters"], "L", "Somme des écarts constatés (signés)", 0),
        "Somme signée des écarts des inventaires de cuve de la période.",
        "/carburant",
    ),
    Card(
        "FUEL_OPEN_ANOMALIES",
        "Dossiers d'anomalie ouverts",
        "carburant",
        "fuel",
        "open_anomaly_cases",
        _count("open_anomaly_cases", "dossier(s)", "Dossiers d'écart pompe non clôturés"),
        "Dossiers d'anomalie de pompe non clôturés, à l'instant de lecture.",
        "/carburant",
    ),
    Card(
        "FUEL_STOCK_ALERTS",
        "Alertes de stock actives",
        "carburant",
        "fuel",
        "active_stock_alerts",
        _count("active_stock_alerts", "alerte(s)", "Cuves sous leur seuil d'alerte"),
        "Alertes de stock bas encore actives, à l'instant de lecture.",
        "/carburant",
    ),
    Card(
        "OPERATING_COST",
        "Coût d'exploitation",
        "finance",
        "costs",
        "sites[].total",
        _operating_cost,
        "Coût complet des engins (main-d'œuvre, pièces, carburant, pneus) sur la période, "
        "dans une seule devise.",
        "/couts",
        objective="OPERATING_COST",
    ),
    Card(
        "REVENUE",
        "Revenus des contrats",
        "finance",
        "revenue",
        "contracts[].amount",
        _revenue_total,
        "Tarif en vigueur × quantité mesurée (pesées valides, compteurs, missions terminées) ; "
        "jamais estimé.",
        "/couts",
    ),
    Card(
        "SITE_MARGIN",
        "Marge sur coût complet",
        "finance",
        "revenue",
        "sites[].margin",
        _site_margin,
        "Revenus des contrats − coût complet des engins, par site, dans une même devise ; "
        "contribution sur coûts directs, pas marge opérationnelle (frais généraux non saisis).",
        "/couts",
    ),
    Card(
        "CONTRACT_MARGIN",
        "Marge par contrat",
        "finance",
        None,
        "—",
        None,
        "Exige une méthode de répartition des coûts entre contrats, choisie et validée par écrit "
        "(docs/REPARTITION_COUTS_CONTRATS.md) : aucune n'est approuvée.",
        "/couts",
        permission="finance.revenue.read",
    ),
    Card(
        "HSE_INCIDENTS",
        "Incidents HSE",
        "hse",
        "hse",
        "incidents",
        _count("incidents", "incident(s)", "Incidents survenus, hors annulés"),
        "Incidents survenus dans les N derniers jours, hors annulés.",
        "/hse",
    ),
    Card(
        "HSE_LOST_TIME",
        "Incidents avec arrêt",
        "hse",
        "hse",
        "lost_time_incidents",
        _count(
            "lost_time_incidents", "incident(s)", "Sans taux de fréquence : heures travaillées non saisies"
        ),
        "Incidents avec arrêt de travail survenus dans les N derniers jours.",
        "/hse",
    ),
    Card(
        "HSE_OPEN_INCIDENTS",
        "Incidents HSE ouverts",
        "hse",
        "hse",
        "open_incidents",
        _count("open_incidents", "incident(s)", "Non clôturés"),
        "Incidents non clôturés, à l'instant de lecture.",
        "/hse",
    ),
    Card(
        "HSE_OVERDUE_ACTIONS",
        "Actions correctives en retard",
        "hse",
        "hse",
        "overdue_actions",
        _count("overdue_actions", "action(s)", "Échéance dépassée, non vérifiées"),
        "Actions correctives ouvertes dont l'échéance est dépassée, à l'instant de lecture.",
        "/hse",
    ),
    Card(
        "HSE_FAILED_INSPECTIONS",
        "Inspections non conformes",
        "hse",
        "hse",
        "failed_inspections",
        lambda s: _exact(
            s.failed_inspections, "inspection(s)", f"Sur {s.inspections} inspection(s) réalisée(s)", 0
        ),
        "Inspections au résultat « non conforme » des N derniers jours.",
        "/hse/inspections",
    ),
    Card(
        "DATA_QUALITY_FINDINGS",
        "Données à vérifier",
        "qualité",
        "quality",
        "checks[].status = TO_REVIEW",
        _quality_findings,
        "Contrôles de qualité exécutés ayant au moins un constat ; état présent.",
        "/qualite-donnees",
    ),
)
BY_CODE = {card.code: card for card in CARDS}


@dataclass(frozen=True)
class Cockpit:
    code: CockpitCode
    title: str
    # Rôles dont c'est le tableau de bord (proposition à valider : docs/COCKPITS.md).
    audience: frozenset[str]
    cards: tuple[str, ...]


COCKPITS: tuple[Cockpit, ...] = (
    Cockpit(
        "DIRECTION",
        "Direction",
        frozenset({"DIRECTION", "AUDITOR"}),
        (
            "FLEET_AVAILABLE_SHARE",
            "TECHNICAL_AVAILABILITY",
            "MEASURED_TONNAGE",
            "PRODUCTIVITY",
            "OPERATING_COST",
            "REVENUE",
            "SITE_MARGIN",
            "CONTRACT_MARGIN",
            "FUEL_DISTRIBUTED",
            "HSE_LOST_TIME",
            "HSE_OPEN_INCIDENTS",
            "DATA_QUALITY_FINDINGS",
        ),
    ),
    Cockpit(
        "FINANCE",
        "Finance",
        frozenset({"FINANCE", "DIRECTION", "AUDITOR"}),
        (
            "REVENUE",
            "OPERATING_COST",
            "SITE_MARGIN",
            "CONTRACT_MARGIN",
            "MEASURED_TONNAGE",
            "FUEL_DISTRIBUTED",
        ),
    ),
    Cockpit(
        "OPERATIONS",
        "Exploitation",
        frozenset({"OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            "FLEET_AVAILABLE_SHARE",
            "FLEET_UNAVAILABLE",
            "OPEN_MISSIONS",
            "CYCLE_TIME",
            "MEASURED_TONNAGE",
            "PENDING_WEIGHINGS",
            "UTILIZATION",
            "PRODUCTIVITY",
            "OPEN_WORK_ORDERS",
            "DATA_QUALITY_FINDINGS",
        ),
    ),
    Cockpit(
        "MAINTENANCE",
        "Maintenance",
        frozenset({"WORKSHOP_CHIEF", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            "TECHNICAL_AVAILABILITY",
            "MTBF",
            "MTTR",
            "UTILIZATION",
            "OPEN_WORK_ORDERS",
            "FLEET_IN_MAINTENANCE",
            "FLEET_UNAVAILABLE",
            "OPERATING_COST",
        ),
    ),
    Cockpit(
        "DISPATCH",
        "Dispatching",
        frozenset({"DISPATCHER", "OPS_MANAGER", "AUDITOR"}),
        ("OPEN_MISSIONS", "CYCLE_TIME", "MEASURED_TONNAGE", "PENDING_WEIGHINGS", "FLEET_AVAILABLE_SHARE"),
    ),
    Cockpit(
        "HSE",
        "HSE",
        frozenset({"HSE", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            "HSE_INCIDENTS",
            "HSE_LOST_TIME",
            "HSE_OPEN_INCIDENTS",
            "HSE_OVERDUE_ACTIONS",
            "HSE_FAILED_INSPECTIONS",
        ),
    ),
    Cockpit(
        "FUEL",
        "Carburant",
        frozenset({"FUEL_MANAGER", "OPS_MANAGER", "DIRECTION", "AUDITOR"}),
        (
            "FUEL_DISTRIBUTED",
            "FUEL_RECEIVED",
            "FUEL_STOCKTAKE_VARIANCE",
            "FUEL_OPEN_ANOMALIES",
            "FUEL_STOCK_ALERTS",
        ),
    ),
)
BY_COCKPIT = {c.code: c for c in COCKPITS}


def available(auth: Authorized) -> list[Cockpit]:
    roles = {g.role_code for g in auth.principal.grants}
    return [c for c in COCKPITS if c.audience & roles]


def _cutoff(now: datetime) -> datetime:
    epoch = datetime(2000, 1, 1, tzinfo=now.tzinfo)
    return now - (now - epoch) % ROUND


def _card(ctx: Context, card: Card) -> CardOut:
    if card.source is None or card.read is None:
        figure = Figure("METHOD_NOT_VALIDATED", "Méthode non validée : aucun chiffre affiché")
        route, period = "aucune (méthode à valider)", "NONE"
    else:
        spec = SOURCES[card.source]
        figure = card.read(ctx.source(card.source))
        route, period = spec.route, spec.period
    return CardOut(
        code=card.code,
        title=card.title,
        module=card.module,
        status=figure.status,
        value=figure.value,
        unit=figure.unit,
        digits=figure.digits,
        comparable=figure.comparable and figure.status == "OK",
        detail=figure.detail,
        definition=card.definition,
        source=f"{route} → {card.field}",
        period=period,
        link=card.link,
    )


def cockpit(
    auth: Authorized, *, code: CockpitCode | None, site_id: uuid.UUID | None, days: int
) -> CockpitOut:
    if days not in PERIODS:
        raise AppError("VALIDATION_ERROR", details=[{"field": "period_days", "type": "not_allowed"}])
    if site_id is not None and site_in_scope(auth.db, auth.scope, site_id) is None:
        raise AppError("NOT_FOUND")
    offered = available(auth)
    if code is not None and code not in {c.code for c in offered}:
        # Cockpit d'un autre public : même réponse qu'une ressource absente.
        raise AppError("NOT_FOUND")
    chosen = BY_COCKPIT[code] if code is not None else (offered[0] if offered else None)
    end = _cutoff(auth.clock.now())
    start = end - timedelta(days=days)
    ctx = Context(auth, site_id, days, start, end)
    cards: list[CardOut] = []
    hidden = 0
    for card_code in chosen.cards if chosen else ():
        card = BY_CODE[card_code]
        if all(ctx.reads(p) for p in card.permissions()):
            cards.append(_card(ctx, card))
        else:
            hidden += 1
    objectives = "SITE_REQUIRED" if site_id is None else "NOT_AUTHORIZED"
    if site_id is not None and ctx.reads("site.objective.read"):
        from app.site_objectives import service as objective_service

        objectives = "AVAILABLE"
        evaluation = objective_service.evaluation(ctx.as_reader("site.objective.read"), site_id, start, end)
        by_indicator: dict[str, IndicatorEvaluation] = {e.indicator: e for e in evaluation.indicators}
        for out in cards:
            target = BY_CODE[out.code].objective
            if target is not None:
                out.objective = by_indicator.get(target)
    return CockpitOut(
        available=[CockpitSummary(code=c.code, title=c.title) for c in offered],
        cockpit=chosen.code if chosen else None,
        title=chosen.title if chosen else None,
        site_id=site_id,
        period_days=days,
        period_start=start,
        period_end=end,
        objectives=objectives,
        cards=cards,
        hidden_cards=hidden,
    )
