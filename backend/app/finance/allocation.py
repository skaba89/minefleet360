"""Répartition analytique des coûts par contrat et marge par contrat (lot 11, FINAL99 phase 7).

Moteur PUR et déterministe : il ne lit pas la base (sauf `read_inputs`, adaptateur séparé), ne dépend ni
de l'heure ni de l'ordre des entrées. AUCUNE méthode n'est activée en production : aucune route ne l'expose,
et le choix d'une méthode est une décision métier du propriétaire et du contrôle de gestion
(docs/REPARTITION_COUTS_CONTRATS.md).

Étapes, pour chaque ligne de coût (une source identifiée, une devise) :
1. affectation directe, si la méthode l'autorise : contrat porté par la ligne, sinon contrat de la mission
   portée par la ligne (mission sans contrat : cible « SANS_CONTRAT ») ;
2. sinon répartition au prorata de l'activité de l'engin (à défaut, du site) de la ligne, selon un inducteur
   (heures, km, tonnes, rotations) ou une combinaison pondérée d'inducteurs ;
3. sinon « non affecté », avec un motif explicite (aucune clé, aucune activité, base nulle, base incomplète,
   base incohérente, mission inconnue, activité hors mission).

Arithmétique : chaque ligne source est arrondie au centime (demi-pair, `ROUND_HALF_EVEN`, comme les montants
existants) ; les parts sont des fractions EXACTES (`fractions.Fraction`) ; chaque cible reçoit la partie
entière de sa part en centimes, puis les centimes restants vont, un par un, aux plus forts restes (méthode de
Hamilton), à égalité à la plus petite clé de cible. La somme affectée plus la somme non affectée égale donc le
total source au centime, par devise, quel que soit l'ordre des entrées. Les devises ne sont jamais mélangées :
aucune conversion.

Marge par contrat = revenu (mesuré, `revenue.contract_revenues`) − coûts affectés, dans une même devise.
Revenu « partiel » ou coût « partiel / insuffisant » : marge PROVISOIRE, avec une borne minimale et/ou
maximale quand elle est calculable, sinon DONNÉES INSUFFISANTES. Aucun chiffre n'est inventé.
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from math import floor
from typing import Literal

from sqlalchemy import and_, func, or_, select

from app.authz.dependencies import Authorized
from app.costs.service import vehicle_costs
from app.dispatch.completion import last_completion
from app.dispatch.models import Mission, Rotation, WeighingTicket
from app.finance.revenue import _decided, _measured, contract_revenues

Driver = Literal["HOURS", "KM", "TONNES", "ROTATIONS"]
DRIVERS: tuple[Driver, ...] = ("HOURS", "KM", "TONNES", "ROTATIONS")
# Seuls le temps et la distance existent hors mission (attente, déplacement à vide, atelier) ; toutes les
# tonnes et rotations mesurées appartiennent à une mission.
IDLE_DRIVERS: frozenset[Driver] = frozenset({"HOURS", "KM"})
CostStatus = Literal["COMPLETE", "ESTIMATED", "PARTIAL", "INSUFFICIENT"]
RevenueStatus = Literal["COMPLETE", "PARTIAL", "INSUFFICIENT"]
MarginStatus = Literal["COMPLETE", "ESTIMATED", "PROVISIONAL", "INSUFFICIENT"]
Rule = Literal["DIRECT_CONTRACT", "DIRECT_MISSION", "PRORATA_VEHICLE", "PRORATA_SITE"]
Reason = Literal[
    "NO_KEY",  # ni contrat, ni mission, ni engin, ni site
    "UNKNOWN_MISSION",  # mission portée par la ligne absente des données d'activité
    "NO_ACTIVITY",  # engin (ou site) sans mission dans la période
    "ZERO_BASE",  # inducteur nul sur toutes les missions de l'engin (ou du site)
    "INCOMPLETE_BASE",  # inducteur inconnu pour au moins une mission
    "INCONSISTENT_BASE",  # activité des missions supérieure à l'activité totale mesurée de l'engin
    "IDLE",  # part de l'activité de l'engin hors mission (méthode sans absorption)
]
NO_CONTRACT = "SANS_CONTRAT"
_IDLE_TARGET = "\x00IDLE"  # pseudo-cible interne, jamais exposée comme contrat
CENT = Decimal("0.01")
ROUNDING = ROUND_HALF_EVEN

REASON_LABELS: dict[str, str] = {
    "NO_KEY": "aucune clé de rattachement (contrat, mission, engin, site)",
    "UNKNOWN_MISSION": "mission inconnue des données d'activité",
    "NO_ACTIVITY": "aucune mission dans la période",
    "ZERO_BASE": "base de répartition nulle",
    "INCOMPLETE_BASE": "base de répartition inconnue pour au moins une mission",
    "INCONSISTENT_BASE": "activité des missions supérieure à l'activité mesurée de l'engin",
    "IDLE": "activité hors mission (non absorbée par la méthode)",
}


# --- Entrées ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CostItem:
    """Une ligne de coût source. `amount` None : coût constaté sans valeur (statut INSUFFICIENT)."""

    source_id: str
    component: str
    amount: Decimal | None
    currency: str | None
    status: CostStatus = "COMPLETE"
    contract_id: str | None = None
    mission_id: str | None = None
    vehicle_id: str | None = None
    site_id: str | None = None


@dataclass(frozen=True)
class Activity:
    """Activité mesurée d'une mission de la période. Une quantité None est INCONNUE, jamais nulle."""

    mission_id: str
    contract_id: str | None
    vehicle_id: str
    site_id: str
    hours: Decimal | None = None
    km: Decimal | None = None
    tonnes: Decimal | None = None
    rotations: Decimal | None = None

    def quantity(self, driver: Driver) -> Decimal | None:
        return {"HOURS": self.hours, "KM": self.km, "TONNES": self.tonnes, "ROTATIONS": self.rotations}[
            driver
        ]


@dataclass(frozen=True)
class VehicleTotals:
    """Activité totale mesurée d'un engin sur la période (missions et hors missions), heures et km."""

    vehicle_id: str
    hours: Decimal | None = None
    km: Decimal | None = None

    def quantity(self, driver: Driver) -> Decimal | None:
        return self.hours if driver == "HOURS" else self.km if driver == "KM" else None


@dataclass(frozen=True)
class Method:
    """Méthode de répartition. Aucune n'est imposée : voir docs/REPARTITION_COUTS_CONTRATS.md.

    - `weights` : poids (≥ 0, au moins un > 0) des inducteurs, normalisés par leur somme ;
    - `direct` : affectation directe par contrat ou mission avant toute répartition ;
    - `absorb_idle` : True, le coût d'un engin est entièrement réparti sur ses missions ; False, la part de
      ses heures (ou km) hors mission reste « non affectée » (motif IDLE) ; exige l'activité totale.
    """

    weights: tuple[tuple[Driver, Decimal], ...]
    direct: bool = True
    absorb_idle: bool = True

    @staticmethod
    def of(
        weights: Mapping[Driver, Decimal | int | str], *, direct: bool = True, absorb_idle: bool = True
    ) -> "Method":
        pairs = tuple(sorted((d, Decimal(str(w))) for d, w in weights.items()))
        return Method(weights=pairs, direct=direct, absorb_idle=absorb_idle)

    def validate(self) -> None:
        seen = [d for d, _ in self.weights]
        if len(set(seen)) != len(seen) or any(d not in DRIVERS for d in seen):
            raise ValueError("inducteurs inconnus ou en double")
        if any(not w.is_finite() or w < 0 for _, w in self.weights):
            raise ValueError("poids négatif ou non fini")
        if not any(w > 0 for _, w in self.weights):
            raise ValueError("au moins un inducteur de poids positif est requis")

    @property
    def active(self) -> tuple[tuple[Driver, Decimal], ...]:
        return tuple((d, w) for d, w in self.weights if w > 0)


@dataclass(frozen=True)
class RevenueFact:
    """Revenu mesuré d'un contrat. PARTIAL : `amount` est un minimum ; `upper`, un maximum s'il est connu."""

    contract_id: str
    amount: Decimal | None
    currency: str | None
    status: RevenueStatus
    upper: Decimal | None = None
    sources: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()


# --- Sorties ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class BasisTrace:
    driver: Driver
    weight: Decimal
    target_quantity: Decimal  # activité de la cible dans le groupe réparti
    pool_quantity: Decimal  # dénominateur (activité des missions, ou activité totale de l'engin)


@dataclass(frozen=True)
class AllocationLine:
    source_id: str
    component: str
    currency: str
    target: str  # identifiant de contrat, ou NO_CONTRACT
    amount: Decimal
    rule: Rule
    status: CostStatus
    missions: tuple[str, ...]
    basis: tuple[BasisTrace, ...] = ()


@dataclass(frozen=True)
class UnallocatedLine:
    source_id: str
    component: str
    currency: str
    amount: Decimal
    reason: Reason
    detail: str


@dataclass(frozen=True)
class UnvaluedItem:
    """Coût constaté sans montant : il n'entre dans aucun total, mais rend incomplet le coût de ses cibles."""

    source_id: str
    component: str
    targets: tuple[str, ...]
    detail: str


@dataclass(frozen=True)
class CurrencyTotals:
    currency: str
    source: Decimal
    allocated: Decimal
    unallocated: Decimal


@dataclass(frozen=True)
class AllocationResult:
    method: Method
    lines: tuple[AllocationLine, ...]
    unallocated: tuple[UnallocatedLine, ...]
    unvalued: tuple[UnvaluedItem, ...]
    totals: tuple[CurrencyTotals, ...]
    # Cibles dont le coût n'est qu'un minimum (ligne partielle ou coût sans montant qui leur revient).
    incomplete_targets: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class ContractMargin:
    contract_id: str  # identifiant de contrat, ou NO_CONTRACT
    currency: str | None
    revenue: Decimal | None
    revenue_status: RevenueStatus
    cost: Decimal | None
    cost_complete: bool
    cost_estimated: bool
    margin: Decimal | None
    margin_min: Decimal | None
    margin_max: Decimal | None
    status: MarginStatus
    reasons: tuple[str, ...]
    cost_sources: tuple[str, ...]
    revenue_sources: tuple[str, ...]


# --- Moteur -------------------------------------------------------------------------------------------------


@dataclass
class _Route:
    rule: Rule
    shares: dict[str, Fraction]  # somme = 1 (pseudo-cible IDLE comprise)
    missions: dict[str, tuple[str, ...]]
    basis: dict[str, tuple[BasisTrace, ...]]


@dataclass(frozen=True)
class _Refusal:
    reason: Reason
    detail: str


def _cents(amount: Decimal) -> int:
    return int(amount.quantize(CENT, rounding=ROUNDING) * 100)


def split_cents(total_cents: int, shares: Mapping[str, Fraction]) -> dict[str, int]:
    """Répartit un nombre entier de centimes selon des parts exactes de somme 1 (Hamilton, plus forts restes).

    Déterministe et indépendant de l'ordre : à reste égal, la plus petite clé reçoit le centime. Le signe
    est conservé (un avoir se répartit comme un coût) ; la somme rendue est exactement `total_cents`.
    """
    if sum(shares.values(), Fraction(0)) != 1 or any(s < 0 for s in shares.values()):
        raise ValueError("les parts doivent être positives et de somme 1")
    sign = -1 if total_cents < 0 else 1
    magnitude = abs(total_cents)
    raw = {key: magnitude * share for key, share in shares.items()}
    out = {key: floor(value) for key, value in raw.items()}
    rest = magnitude - sum(out.values())
    for key in sorted(raw, key=lambda k: (-(raw[k] - out[k]), k))[:rest]:
        out[key] += 1
    return {key: sign * value for key, value in out.items()}


def _check_inputs(costs: Sequence[CostItem], activity: Sequence[Activity]) -> dict[str, str | None]:
    sources = [c.source_id for c in costs]
    if len(set(sources)) != len(sources):
        raise ValueError("identifiant de ligne de coût en double")
    contracts: dict[str, str | None] = {}
    for a in activity:
        if a.mission_id in contracts:
            raise ValueError(f"mission {a.mission_id} en double dans l'activité")
        contracts[a.mission_id] = a.contract_id
        for driver in DRIVERS:
            q = a.quantity(driver)
            if q is not None and (not q.is_finite() or q < 0):
                raise ValueError(f"quantité {driver} négative ou non finie pour la mission {a.mission_id}")
    for c in costs:
        if c.amount is not None:
            if not c.amount.is_finite():
                raise ValueError(f"montant non fini : {c.source_id}")
            if c.currency is None and c.amount != 0:
                raise ValueError(f"montant sans devise : {c.source_id}")
        if c.status == "INSUFFICIENT" and c.amount is not None:
            raise ValueError(f"ligne « insuffisante » avec un montant : {c.source_id}")
    return contracts


def _prorata(
    pool: Sequence[Activity],
    method: Method,
    totals: Mapping[str, VehicleTotals],
    rule: Rule,
) -> _Route | _Refusal:
    if not pool:
        return _Refusal("NO_ACTIVITY", REASON_LABELS["NO_ACTIVITY"])
    weights = method.active
    weight_sum = sum((Fraction(w) for _, w in weights), Fraction(0))
    shares: dict[str, Fraction] = defaultdict(Fraction)
    by_target: dict[str, list[Activity]] = defaultdict(list)
    for a in pool:
        by_target[a.contract_id or NO_CONTRACT].append(a)
    traces: dict[str, list[BasisTrace]] = defaultdict(list)
    for driver, weight in weights:
        quantities = {a.mission_id: a.quantity(driver) for a in pool}
        unknown = sorted(m for m, q in quantities.items() if q is None)
        if unknown:
            return _Refusal("INCOMPLETE_BASE", f"{driver} inconnu pour la mission {unknown[0]}")
        missions_total = sum((q for q in quantities.values() if q is not None), Decimal("0"))
        denominator = missions_total
        if not method.absorb_idle and driver in IDLE_DRIVERS:
            vehicles = sorted({a.vehicle_id for a in pool})
            measured: list[Decimal] = []
            for v in vehicles:
                total = totals[v].quantity(driver) if v in totals else None
                if total is None:
                    return _Refusal("INCOMPLETE_BASE", f"{driver} total inconnu pour l'engin {v}")
                measured.append(total)
            denominator = sum(measured, Decimal("0"))
            if missions_total > denominator:
                return _Refusal(
                    "INCONSISTENT_BASE",
                    f"{driver} des missions {missions_total} > {driver} mesuré {denominator}",
                )
        if denominator == 0:
            return _Refusal("ZERO_BASE", f"{driver} nul sur toutes les missions")
        for target, items in by_target.items():
            q = sum((a.quantity(driver) or Decimal("0") for a in items), Decimal("0"))
            shares[target] += Fraction(weight) / weight_sum * Fraction(q) / Fraction(denominator)
            traces[target].append(BasisTrace(driver, weight, q, denominator))
        if denominator > missions_total:
            idle = Fraction(denominator - missions_total) / Fraction(denominator)
            shares[_IDLE_TARGET] += Fraction(weight) / weight_sum * idle
            traces[_IDLE_TARGET].append(BasisTrace(driver, weight, denominator - missions_total, denominator))
    return _Route(
        rule,
        dict(shares),
        {t: tuple(sorted(a.mission_id for a in items)) for t, items in by_target.items()},
        {t: tuple(v) for t, v in traces.items()},
    )


def _route(
    item: CostItem,
    method: Method,
    contracts: Mapping[str, str | None],
    by_vehicle: Mapping[str, Sequence[Activity]],
    by_site: Mapping[str, Sequence[Activity]],
    totals: Mapping[str, VehicleTotals],
) -> _Route | _Refusal:
    if method.direct and item.contract_id is not None:
        return _Route("DIRECT_CONTRACT", {item.contract_id: Fraction(1)}, {item.contract_id: ()}, {})
    if method.direct and item.mission_id is not None:
        if item.mission_id not in contracts:
            return _Refusal("UNKNOWN_MISSION", f"{REASON_LABELS['UNKNOWN_MISSION']} : {item.mission_id}")
        target = contracts[item.mission_id] or NO_CONTRACT
        return _Route("DIRECT_MISSION", {target: Fraction(1)}, {target: (item.mission_id,)}, {})
    if item.vehicle_id is not None:
        return _prorata(by_vehicle.get(item.vehicle_id, ()), method, totals, "PRORATA_VEHICLE")
    if item.site_id is not None:
        return _prorata(by_site.get(item.site_id, ()), method, totals, "PRORATA_SITE")
    return _Refusal("NO_KEY", REASON_LABELS["NO_KEY"])


def allocate(
    costs: Iterable[CostItem],
    activity: Iterable[Activity],
    method: Method,
    *,
    vehicle_totals: Iterable[VehicleTotals] = (),
) -> AllocationResult:
    """Répartit chaque ligne de coût ; conservation des totaux vérifiée au centime, par devise."""
    method.validate()
    cost_items = sorted(costs, key=lambda c: c.source_id)
    activities = sorted(activity, key=lambda a: a.mission_id)
    contracts = _check_inputs(cost_items, activities)
    totals = {t.vehicle_id: t for t in vehicle_totals}
    by_vehicle: dict[str, list[Activity]] = defaultdict(list)
    by_site: dict[str, list[Activity]] = defaultdict(list)
    for a in activities:
        by_vehicle[a.vehicle_id].append(a)
        by_site[a.site_id].append(a)

    lines: list[AllocationLine] = []
    unallocated: list[UnallocatedLine] = []
    unvalued: list[UnvaluedItem] = []
    incomplete: set[str] = set()
    source_total: dict[str, int] = defaultdict(int)
    for item in cost_items:
        route = _route(item, method, contracts, by_vehicle, by_site, totals)
        if item.amount is None:
            targets = (
                tuple(sorted(t for t, s in route.shares.items() if s > 0 and t != _IDLE_TARGET))
                if isinstance(route, _Route)
                else ()
            )
            incomplete.update(targets)
            detail = "coût constaté sans montant" + (
                "" if isinstance(route, _Route) else f" ; {route.detail}"
            )
            unvalued.append(UnvaluedItem(item.source_id, item.component, targets, detail))
            continue
        cents = _cents(item.amount)
        if cents == 0:
            continue
        assert item.currency is not None  # contrôlé par _check_inputs
        source_total[item.currency] += cents
        if isinstance(route, _Refusal):
            unallocated.append(
                UnallocatedLine(
                    item.source_id,
                    item.component,
                    item.currency,
                    Decimal(cents).scaleb(-2),
                    route.reason,
                    route.detail,
                )
            )
            continue
        if item.status in ("PARTIAL", "INSUFFICIENT"):
            incomplete.update(t for t, s in route.shares.items() if s > 0 and t != _IDLE_TARGET)
        for target, part in sorted(split_cents(cents, route.shares).items()):
            if part == 0:
                continue
            amount = Decimal(part).scaleb(-2)
            if target == _IDLE_TARGET:
                detail = ", ".join(
                    f"{b.driver} {b.target_quantity}/{b.pool_quantity}" for b in route.basis.get(target, ())
                )
                unallocated.append(
                    UnallocatedLine(item.source_id, item.component, item.currency, amount, "IDLE", detail)
                )
            else:
                lines.append(
                    AllocationLine(
                        source_id=item.source_id,
                        component=item.component,
                        currency=item.currency,
                        target=target,
                        amount=amount,
                        rule=route.rule,
                        status=item.status,
                        missions=route.missions.get(target, ()),
                        basis=route.basis.get(target, ()),
                    )
                )
    result_totals = []
    for currency in sorted(source_total):
        allocated = sum((ln.amount for ln in lines if ln.currency == currency), Decimal("0.00"))
        rest = sum((u.amount for u in unallocated if u.currency == currency), Decimal("0.00"))
        source = Decimal(source_total[currency]).scaleb(-2)
        if allocated + rest != source:  # garde-fou : ne peut pas arriver, mais jamais en silence
            raise ArithmeticError(f"conservation violée en {currency} : {allocated} + {rest} ≠ {source}")
        result_totals.append(CurrencyTotals(currency, source, allocated, rest))
    return AllocationResult(
        method=method,
        lines=tuple(lines),
        unallocated=tuple(unallocated),
        unvalued=tuple(unvalued),
        totals=tuple(result_totals),
        incomplete_targets=frozenset(incomplete),
    )


def contract_margins(result: AllocationResult, revenues: Iterable[RevenueFact]) -> list[ContractMargin]:
    """Marge par contrat (et des missions sans contrat) à partir d'une répartition et des revenus mesurés."""
    facts: dict[str, RevenueFact] = {}
    for r in revenues:
        if r.contract_id in facts:
            raise ValueError(f"revenu en double pour le contrat {r.contract_id}")
        if r.upper is not None and (r.amount is None or r.upper < r.amount):
            raise ValueError(f"borne haute de revenu incohérente pour le contrat {r.contract_id}")
        facts[r.contract_id] = r
    costs: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    sources: dict[str, set[str]] = defaultdict(set)
    estimated: set[str] = set()
    for line in result.lines:
        costs[line.target][line.currency] += line.amount
        sources[line.target].add(line.source_id)
        if line.status == "ESTIMATED":
            estimated.add(line.target)
    for item in result.unvalued:
        for target in item.targets:
            sources[target].add(item.source_id)
    out = []
    targets = set(facts) | set(costs) | set(result.incomplete_targets)
    for target in sorted(targets):
        out.append(_margin(target, facts.get(target), costs.get(target, {}), result, sources, estimated))
    return out


def _margin(
    target: str,
    fact: RevenueFact | None,
    cost_by_currency: Mapping[str, Decimal],
    result: AllocationResult,
    sources: Mapping[str, set[str]],
    estimated: set[str],
) -> ContractMargin:
    reasons: list[str] = []
    cost_complete = target not in result.incomplete_targets
    if not cost_complete:
        reasons.append("coût incomplet : une ligne de coût affectée est partielle ou sans montant (minimum)")
    if not cost_by_currency:
        reasons.append("aucun coût affecté par la méthode")
    currencies = sorted(cost_by_currency)
    cost_currency = currencies[0] if len(currencies) == 1 else None
    cost: Decimal | None = (
        cost_by_currency[currencies[0]] if len(currencies) == 1 else None if currencies else Decimal("0.00")
    )
    revenue_status: RevenueStatus = fact.status if fact else "INSUFFICIENT"
    revenue = fact.amount.quantize(CENT, rounding=ROUNDING) if fact and fact.amount is not None else None
    if revenue is None:
        revenue_status = "INSUFFICIENT"
    if fact is not None:
        reasons.extend(fact.missing)
    is_estimated = target in estimated

    def make(
        status: MarginStatus,
        currency: str | None,
        margin: Decimal | None = None,
        low: Decimal | None = None,
        high: Decimal | None = None,
    ) -> ContractMargin:
        return ContractMargin(
            contract_id=target,
            currency=currency,
            revenue=revenue,
            revenue_status=revenue_status,
            cost=cost,
            cost_complete=cost_complete,
            cost_estimated=is_estimated,
            margin=margin,
            margin_min=low,
            margin_max=high,
            status=status,
            reasons=tuple(reasons),
            cost_sources=tuple(sorted(sources.get(target, ()))),
            revenue_sources=tuple(sorted(fact.sources)) if fact else (),
        )

    if target == NO_CONTRACT:
        reasons.append("missions sans contrat : revenu inconnu")
        return make("INSUFFICIENT", cost_currency)
    if len(currencies) > 1:
        reasons.append("coûts affectés en plusieurs devises : aucune conversion")
        return make("INSUFFICIENT", None)
    if fact is None or revenue is None:
        reasons.append("revenu indisponible (aucun revenu mesuré et valorisé)")
        return make("INSUFFICIENT", cost_currency)
    if cost_currency and fact.currency and fact.currency != cost_currency:
        reasons.append("devises différentes entre revenu et coût : aucune conversion")
        return make("INSUFFICIENT", None)
    currency = fact.currency or cost_currency
    assert cost is not None  # une seule devise de coût, ou aucune
    if revenue_status == "COMPLETE" and cost_complete:
        margin = revenue - cost
        return make("ESTIMATED" if is_estimated else "COMPLETE", currency, margin, margin, margin)
    if revenue_status != "COMPLETE":
        reasons.append("revenu partiel : montant minimum")
    revenue_max = (
        revenue
        if revenue_status == "COMPLETE"
        else fact.upper.quantize(CENT, rounding=ROUNDING)
        if fact.upper is not None
        else None
    )
    low = revenue - cost if cost_complete else None
    high = revenue_max - cost if revenue_max is not None else None
    if low is None and high is None:
        reasons.append("aucune borne de marge calculable")
        return make("INSUFFICIENT", currency)
    if is_estimated:
        reasons.append("bornes calculées sur des coûts estimés")
    return make("PROVISIONAL", currency, None, low, high)


def conserved(result: AllocationResult) -> bool:
    """Somme affectée + non affectée = total source, au centime, pour chaque devise."""
    return all(t.allocated + t.unallocated == t.source for t in result.totals)


# --- Adaptateur base de données (lecture seule, tenant courant par RLS) -------------------------------------


@dataclass(frozen=True)
class AllocationInputs:
    costs: tuple[CostItem, ...]
    activity: tuple[Activity, ...]
    vehicle_totals: tuple[VehicleTotals, ...]
    revenues: tuple[RevenueFact, ...]


def read_inputs(
    auth: Authorized,
    *,
    start: datetime,
    end: datetime,
    sites: frozenset[uuid.UUID] | None,
    drivers: Iterable[Driver] = DRIVERS,
) -> AllocationInputs:
    """Entrées du moteur pour le tenant courant (RLS) et les sites donnés, sans aucune écriture.

    - coûts : coût complet par engin et composante (`costs.service.vehicle_costs`), une ligne par engin ×
      composante, rattachée à l'engin et à son site ACTUEL (le coût complet ne connaît pas d'autre clé) ;
    - activité : missions terminées dans [start, end) ; rotations terminées et tonnes des pesées valides de
      ces missions (tonnes inconnues si une rotation terminée n'a pas de pesée valide) ; heures et km mesurés
      autour de la mission (`revenue._measured`, fenêtres de 2 h), lus seulement si la méthode les utilise ;
    - totaux d'engin : heures et km de la période (`metered_progress`, définition #968) ;
    - revenus : `revenue.contract_revenues` (tarif × quantité mesurée).
    """
    wanted = set(drivers)
    db = auth.db
    vehicle_rows = vehicle_costs(auth, start=start, end=end, site_ids=sites)
    costs: list[CostItem] = []
    for row in vehicle_rows:
        for name in ("fuel", "parts", "labour", "tyres"):
            component = getattr(row, name)
            if component.amount == 0 and component.status == "COMPLETE":
                continue  # aucune activité pour cette composante
            costs.append(
                CostItem(
                    source_id=f"cout-engin/{row.vehicle_id}/{name}",
                    component=name.upper(),
                    amount=component.amount,
                    currency=component.currency,
                    status=component.status,
                    vehicle_id=str(row.vehicle_id),
                    site_id=str(row.site_id),
                )
            )
    scope = [] if sites is None else [Mission.site_id.in_(sites)]
    done = last_completion()  # D4-B : dernière fin, missions terminées seulement (F1, F2)
    completed = db.execute(
        select(
            Mission.mission_id,
            Mission.contract_id,
            Mission.vehicle_id,
            Mission.site_id,
            func.max(done.c.completed_at),
        )
        .join(done, done.c.mission_id == Mission.mission_id)
        .where(
            *scope,
            done.c.completed_at >= start,
            done.c.completed_at < end,
        )
        .group_by(Mission.mission_id, Mission.contract_id, Mission.vehicle_id, Mission.site_id)
    ).all()
    ids = [r[0] for r in completed]
    rotations: dict[uuid.UUID, int] = defaultdict(int)
    unweighed: set[uuid.UUID] = set()
    tonnes: dict[uuid.UUID, Decimal] = defaultdict(Decimal)
    if ids:
        valid = or_(WeighingTicket.source == "WEIGHBRIDGE", _decided("APPROVED"))
        for mission_id, net_kg in db.execute(
            select(Rotation.mission_id, func.sum(WeighingTicket.net_kg))
            .select_from(Rotation)
            .outerjoin(
                WeighingTicket,
                and_(
                    WeighingTicket.tenant_id == Rotation.tenant_id,
                    WeighingTicket.rotation_id == Rotation.rotation_id,
                    ~_decided("VOIDED"),
                    valid,
                ),
            )
            .where(Rotation.mission_id.in_(ids), Rotation.status == "COMPLETED")
            .group_by(Rotation.mission_id, Rotation.rotation_id)
        ).all():
            rotations[mission_id] += 1
            if net_kg is None:
                unweighed.add(mission_id)
            else:
                tonnes[mission_id] += Decimal(net_kg) / 1000
    activity: list[Activity] = []
    for mission_id, contract_id, vehicle_id, site_id, finished_at in completed:
        measured: dict[str, Decimal | None] = {"HOUR": None, "KM": None}
        for basis, driver in (("HOUR", "HOURS"), ("KM", "KM")):
            if driver in wanted:
                measured[basis], _ = _measured(auth, mission_id, vehicle_id, basis, finished_at)
        activity.append(
            Activity(
                mission_id=str(mission_id),
                contract_id=str(contract_id) if contract_id else None,
                vehicle_id=str(vehicle_id),
                site_id=str(site_id),
                hours=measured["HOUR"],
                km=measured["KM"],
                tonnes=None if mission_id in unweighed else tonnes[mission_id],
                rotations=Decimal(rotations[mission_id]),
            )
        )
    totals = tuple(VehicleTotals(str(r.vehicle_id), hours=r.hours, km=r.km) for r in vehicle_rows)
    revenues = tuple(
        RevenueFact(
            contract_id=str(r.contract_id),
            amount=r.amount,
            currency=r.currency,
            status=r.status,
            sources=(r.contract_reference,),
            missing=tuple(r.missing),
        )
        for r in contract_revenues(auth, start=start, end=end, sites=sites)
    )
    return AllocationInputs(tuple(costs), tuple(activity), totals, revenues)
