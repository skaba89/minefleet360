"""Revenus par contrat et marge sur coût complet par site (contrôle de gestion, tranche 3).

Décision du 17 novembre 2026 : revenu = tarif en vigueur × quantité MESURÉE, jamais estimée.
- TONNE : tonnes nettes des pesées valides des missions rattachées au contrat (pesée non annulée ; saisie
  dégradée seulement si approuvée), tarif en vigueur à la date UTC de la pesée ;
- MISSION : forfait par mission terminée sur la période, tarif en vigueur à la date UTC de fin ;
- HOUR / KM (décision du 18 novembre 2026) : quantité = relevé du compteur de l'engin juste après la fin
  moins relevé juste avant le départ, chacun dans une fenêtre de 2 h ; sans ces deux relevés, avec une remise
  à zéro entre les deux ou une mission réaffectée (autre engin) : quantité non mesurée, « insuffisant » ;
- pas de tarif en vigueur à la date d'un fait mesuré : revenu « partiel » (minimum) ou « insuffisant » ;
- pesée dégradée en attente d'approbation : exclue et signalée (revenu « partiel ») ;
- rotation livrée sans aucune pesée, sous un tarif à la tonne : comptée et signalée (revenu « partiel ») ;
- mode de tarification changé entre la pesée et la fin d'une même mission (tonne d'un côté, autre mode de
  l'autre) : la mission n'est pas valorisée et c'est signalé. Sans cette garde, elle était facturée deux fois
  (tonnes + forfait) ou pas du tout, sans motif (défaut corrigé au lot 11, FINAL99 phase 7).
Marge du site = revenus des contrats − coût complet des engins du site (`vehicle_costs`), seulement dans une
même devise. Les missions terminées sans contrat rendent la marge « partielle » : leur revenu n'est pas connu.
Une marge « partielle » dit dans quel sens elle peut bouger (`margin_bound`), sans jamais estimer l'écart.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import and_, exists, func, select

from app.authz.dependencies import Authorized
from app.costs.service import CENT, SEVERITY, site_totals, vehicle_costs
from app.dispatch.completion import last_completion
from app.dispatch.models import Mission, MissionEvent, Rotation, WeighingTicket, WeighingTicketDecision
from app.finance.models import ContractTariff
from app.fleet.models import VehicleMeterReading
from app.legal.contracts import contract_references

Status = Literal["COMPLETE", "PARTIAL", "INSUFFICIENT"]
MarginStatus = Literal["COMPLETE", "ESTIMATED", "PARTIAL", "INSUFFICIENT"]
# AT_LEAST : il manque du revenu ; AT_MOST : il manque du coût ; UNKNOWN : il manque des deux.
MarginBound = Literal["AT_LEAST", "AT_MOST", "UNKNOWN"]
TONNE = Decimal("1000")


class ContractRevenue(BaseModel):
    contract_id: uuid.UUID
    contract_reference: str
    site_id: uuid.UUID
    amount: Decimal | None
    currency: str | None
    status: Status
    tonnes: Decimal  # tonnes nettes mesurées valorisées ou non
    hours: Decimal = Decimal("0")  # heures moteur mesurées (début/fin de mission) et valorisées
    km: Decimal = Decimal("0")  # km mesurés (début/fin de mission) et valorisés
    missions_completed: int
    unweighed_rotations: int  # livrées sans pesée sous un tarif à la tonne : tonnage non facturé
    missing: list[str]


class SiteMargin(BaseModel):
    site_id: uuid.UUID
    revenue: Decimal | None
    revenue_status: Status
    cost: Decimal | None
    cost_status: str
    currency: str | None
    margin: Decimal | None
    margin_percent: Decimal | None
    margin_status: MarginStatus
    margin_bound: MarginBound | None
    missions_without_contract: int
    not_comparable_reason: str | None


@dataclass
class _Acc:
    site_id: uuid.UUID
    amounts: dict[str, Decimal] = field(default_factory=lambda: defaultdict(Decimal))
    tonnes: Decimal = Decimal("0")
    hours: Decimal = Decimal("0")
    km: Decimal = Decimal("0")
    missions: int = 0
    unweighed: int = 0
    mixed: set[uuid.UUID] = field(default_factory=set)  # missions sous deux modes de tarification
    missing: set[str] = field(default_factory=set)
    valued: bool = False

    @property
    def status(self) -> Status:
        if not self.missing:
            return "COMPLETE"
        return "PARTIAL" if self.valued and len(self.amounts) == 1 else "INSUFFICIENT"


METER_WINDOW = timedelta(hours=2)
METER_KIND = {"HOUR": "HOUR_METER", "KM": "ODOMETER_KM"}


def _measured(
    auth: Authorized, mission_id: uuid.UUID, vehicle_id: uuid.UUID, basis: str, finished_at: datetime
) -> tuple[Decimal | None, str]:
    """Heures moteur ou km de la mission : relevé après la fin − relevé avant le départ (fenêtres de 2 h)."""
    db = auth.db
    events = db.execute(
        select(MissionEvent.event_type, func.min(MissionEvent.occurred_at))
        .where(MissionEvent.mission_id == mission_id, MissionEvent.event_type.in_(("DEPARTED", "REASSIGNED")))
        .group_by(MissionEvent.event_type)
    ).all()
    seen = dict(events)
    if "REASSIGNED" in seen:
        return None, "mission réaffectée : compteur d'un seul engin non mesurable"
    departed = seen.get("DEPARTED")
    if departed is None:
        return None, "départ non enregistré"
    kind = METER_KIND[basis]
    readings = VehicleMeterReading
    before = db.execute(
        select(readings.value, readings.read_at)
        .where(
            readings.vehicle_id == vehicle_id,
            readings.meter_kind == kind,
            readings.read_at <= departed,
            readings.read_at >= departed - METER_WINDOW,
        )
        .order_by(readings.read_at.desc())
        .limit(1)
    ).first()
    after = db.execute(
        select(readings.value, readings.read_at)
        .where(
            readings.vehicle_id == vehicle_id,
            readings.meter_kind == kind,
            readings.read_at >= finished_at,
            readings.read_at <= finished_at + METER_WINDOW,
        )
        .order_by(readings.read_at.asc())
        .limit(1)
    ).first()
    if before is None or after is None:
        side = "au départ" if before is None else "à la fin"
        return None, f"relevé {kind} manquant {side} (fenêtre de 2 h)"
    reset = db.execute(
        select(func.count()).where(
            readings.vehicle_id == vehicle_id,
            readings.meter_kind == kind,
            readings.reset_reason.is_not(None),
            readings.read_at > before.read_at,
            readings.read_at <= after.read_at,
        )
    ).scalar_one()
    if reset or after.value < before.value:
        return None, f"remise à zéro du compteur {kind} pendant la mission"
    return after.value - before.value, ""


def _tariffs(auth: Authorized, contract_ids: set[uuid.UUID]) -> dict[uuid.UUID, list[ContractTariff]]:
    out: dict[uuid.UUID, list[ContractTariff]] = defaultdict(list)
    if not contract_ids:
        return out
    stmt = (
        select(ContractTariff)
        .where(ContractTariff.contract_id.in_(contract_ids))
        .order_by(ContractTariff.valid_from.desc())
    )
    for tariff in auth.db.execute(stmt).scalars():
        out[tariff.contract_id].append(tariff)
    return out


def _in_force(versions: list[ContractTariff], day: date) -> ContractTariff | None:
    return next((t for t in versions if t.valid_from <= day), None)


def _value(acc: _Acc, tariff: ContractTariff | None, basis: str, quantity: Decimal, day: date) -> None:
    if tariff is None:
        acc.missing.add(f"aucun tarif en vigueur le {day.isoformat()}")
    elif tariff.basis != basis:
        acc.missing.add(f"tarif {tariff.basis} : quantité non mesurée par mission")
    else:
        acc.amounts[tariff.currency] += quantity * tariff.unit_price
        acc.valued = True


def _decided(kind: str):  # type: ignore[no-untyped-def]
    return exists().where(
        WeighingTicketDecision.tenant_id == WeighingTicket.tenant_id,
        WeighingTicketDecision.weighing_ticket_id == WeighingTicket.weighing_ticket_id,
        WeighingTicketDecision.decision == kind,
    )


def _mixed_basis(
    auth: Authorized, mission_ids: set[uuid.UUID], versions: dict[uuid.UUID, list[ContractTariff]]
) -> set[uuid.UUID]:
    """Missions dont la pesée et la fin relèvent de modes différents, l'un d'eux étant la tonne.

    Toutes les pesées non annulées et la fin de la mission sont lues, même hors période : une pesée du mois
    précédent sous un tarif à la tonne et une fin ce mois-ci sous un forfait factureraient deux fois la
    mission.
    """
    if not mission_ids:
        return set()
    weighed = auth.db.execute(
        select(Mission.mission_id, Mission.contract_id, WeighingTicket.weighed_at)
        .join(WeighingTicket, WeighingTicket.mission_id == Mission.mission_id)
        .where(Mission.mission_id.in_(mission_ids), ~_decided("VOIDED"))
    ).all()
    done = last_completion()  # D4-B : dernière fin, missions terminées seulement (F1, F2)
    finished = auth.db.execute(
        select(Mission.mission_id, Mission.contract_id, func.max(done.c.completed_at))
        .join(done, done.c.mission_id == Mission.mission_id)
        .where(Mission.mission_id.in_(mission_ids))
        .group_by(Mission.mission_id, Mission.contract_id)
    ).all()
    bases: dict[uuid.UUID, set[str]] = defaultdict(set)
    for mission_id, contract_id, at in (*weighed, *finished):
        tariff = _in_force(versions.get(contract_id, []), at.date()) if contract_id else None
        if tariff is not None:
            bases[mission_id].add(tariff.basis)
    return {m for m, found in bases.items() if "TONNE" in found and len(found) > 1}


def contract_revenues(
    auth: Authorized, *, start: datetime, end: datetime, sites: frozenset[uuid.UUID] | None
) -> list[ContractRevenue]:
    db = auth.db
    scope = [Mission.contract_id.is_not(None)]
    if sites is not None:
        scope.append(Mission.site_id.in_(sites))
    tickets = db.execute(
        select(
            Mission.contract_id,
            Mission.site_id,
            Mission.mission_id,
            WeighingTicket.weighed_at,
            WeighingTicket.net_kg,
            and_(WeighingTicket.source == "MANUAL_DEGRADED", ~_decided("APPROVED")).label("pending"),
        )
        .join(WeighingTicket, WeighingTicket.mission_id == Mission.mission_id)
        .where(
            *scope, WeighingTicket.weighed_at >= start, WeighingTicket.weighed_at < end, ~_decided("VOIDED")
        )
    ).all()
    done = last_completion()  # D4-B : dernière fin, missions terminées seulement (F1, F2)
    completed = db.execute(
        select(
            Mission.contract_id,
            Mission.site_id,
            func.max(done.c.completed_at),
            Mission.mission_id,
            Mission.vehicle_id,
        )
        .join(done, done.c.mission_id == Mission.mission_id)
        .where(
            *scope,
            done.c.completed_at >= start,
            done.c.completed_at < end,
        )
        .group_by(Mission.mission_id, Mission.contract_id, Mission.site_id, Mission.vehicle_id)
    ).all()
    unweighed = db.execute(
        select(Mission.contract_id, Mission.site_id, Rotation.unloaded_at)
        .join(Rotation, Rotation.mission_id == Mission.mission_id)
        .where(
            *scope,
            Rotation.status == "COMPLETED",
            Rotation.unloaded_at >= start,
            Rotation.unloaded_at < end,
            ~exists().where(
                WeighingTicket.tenant_id == Rotation.tenant_id,
                WeighingTicket.rotation_id == Rotation.rotation_id,
                ~_decided("VOIDED"),
            ),
        )
    ).all()
    contract_ids = {r[0] for rows in (tickets, completed, unweighed) for r in rows if r[0]}
    versions = _tariffs(auth, contract_ids)
    mixed = _mixed_basis(auth, {r[2] for r in tickets} | {r[3] for r in completed}, versions)
    acc: dict[uuid.UUID, _Acc] = {}
    for contract_id, site_id, mission_id, weighed_at, net_kg, pending in tickets:
        assert contract_id is not None  # filtré par la requête
        a = acc.setdefault(contract_id, _Acc(site_id))
        if pending:
            a.missing.add("pesée dégradée en attente d'approbation (exclue)")
            continue
        tonnes = Decimal(net_kg) / TONNE
        a.tonnes += tonnes
        if mission_id in mixed:
            a.mixed.add(mission_id)
            continue
        day = weighed_at.date()
        tariff = _in_force(versions[contract_id], day)
        if tariff is None or tariff.basis == "TONNE":
            _value(a, tariff, "TONNE", tonnes, day)
    for contract_id, site_id, finished_at, mission_id, vehicle_id in completed:
        assert contract_id is not None  # filtré par la requête
        a = acc.setdefault(contract_id, _Acc(site_id))
        a.missions += 1
        if mission_id in mixed:
            a.mixed.add(mission_id)
            continue
        day = finished_at.date()
        tariff = _in_force(versions[contract_id], day)
        if tariff is None or tariff.basis == "MISSION":
            _value(a, tariff, "MISSION", Decimal("1"), day)
        elif tariff.basis in ("HOUR", "KM"):
            quantity, reason = _measured(auth, mission_id, vehicle_id, tariff.basis, finished_at)
            if quantity is None:
                a.missing.add(f"tarif {tariff.basis} : {reason}")
            else:
                _value(a, tariff, tariff.basis, quantity, day)
                if tariff.basis == "HOUR":
                    a.hours += quantity
                else:
                    a.km += quantity
    for contract_id, site_id, unloaded_at in unweighed:
        assert contract_id is not None and unloaded_at is not None  # filtrés par la requête
        tariff = _in_force(versions[contract_id], unloaded_at.date())
        if tariff is not None and tariff.basis == "TONNE":
            acc.setdefault(contract_id, _Acc(site_id)).unweighed += 1
    references = contract_references(db, set(acc))
    out = []
    for contract_id, a in acc.items():
        single = len(a.amounts) == 1
        if a.mixed:
            a.missing.add(
                f"{len(a.mixed)} mission(s) : mode de tarification changé entre la pesée et la fin de mission"
                " (non valorisée(s), aucun mode choisi à la place du contrat)"
            )
        if a.unweighed:
            a.missing.add(f"{a.unweighed} rotation(s) livrée(s) sans pesée : tonnage non facturé")
        if len(a.amounts) > 1:
            a.missing.add("plusieurs devises : aucune conversion")
        currency, amount = next(iter(a.amounts.items())) if single else (None, None)
        out.append(
            ContractRevenue(
                contract_id=contract_id,
                contract_reference=references.get(contract_id, "?"),
                site_id=a.site_id,
                amount=amount.quantize(CENT) if amount is not None else None,
                currency=currency,
                status=a.status,
                tonnes=a.tonnes.quantize(Decimal("0.001")),
                hours=a.hours.quantize(Decimal("0.1")),
                km=a.km.quantize(Decimal("0.1")),
                missions_completed=a.missions,
                unweighed_rotations=a.unweighed,
                missing=sorted(a.missing),
            )
        )
    return sorted(out, key=lambda r: (r.amount is None, -(r.amount or 0)))


def _uncontracted(
    auth: Authorized, start: datetime, end: datetime, sites: frozenset[uuid.UUID] | None
) -> dict[uuid.UUID, int]:
    done = last_completion()  # D4-B : dernière fin, missions terminées seulement (F1, F2)
    stmt = (
        select(Mission.site_id, func.count(func.distinct(Mission.mission_id)))
        .join(done, done.c.mission_id == Mission.mission_id)
        .where(
            Mission.contract_id.is_(None),
            done.c.completed_at >= start,
            done.c.completed_at < end,
        )
        .group_by(Mission.site_id)
    )
    if sites is not None:
        stmt = stmt.where(Mission.site_id.in_(sites))
    return {site: int(count) for site, count in auth.db.execute(stmt).all()}


def margin_reliability(
    revenue_status: str, cost_status: str, missions_without_contract: int
) -> tuple[MarginStatus, MarginBound | None]:
    """Fiabilité d'une marge calculée, et sens dans lequel la vraie valeur peut s'en écarter."""
    revenue_missing = revenue_status != "COMPLETE" or missions_without_contract > 0
    cost_missing = SEVERITY[cost_status] >= SEVERITY["PARTIAL"]
    if revenue_missing and cost_missing:
        return "PARTIAL", "UNKNOWN"
    if revenue_missing:
        return "PARTIAL", "AT_LEAST"
    if cost_missing:
        return "PARTIAL", "AT_MOST"
    return ("ESTIMATED" if cost_status == "ESTIMATED" else "COMPLETE"), None


def site_margins(
    auth: Authorized,
    revenues: list[ContractRevenue],
    *,
    start: datetime,
    end: datetime,
    sites: frozenset[uuid.UUID] | None,
) -> list[SiteMargin]:
    costs = {s.site_id: s for s in site_totals(vehicle_costs(auth, start=start, end=end, site_ids=sites))}
    uncontracted = _uncontracted(auth, start, end, sites)
    by_site: dict[uuid.UUID, list[ContractRevenue]] = defaultdict(list)
    for r in revenues:
        by_site[r.site_id].append(r)
    out = []
    for site_id in sorted(set(by_site) | set(costs), key=str):
        items = by_site.get(site_id, [])
        currencies = {r.currency for r in items if r.currency}
        status: Status = max((r.status for r in items), key=lambda s: SEVERITY[s], default="COMPLETE")
        revenue: Decimal | None
        if len(currencies) > 1 or any(r.amount is None for r in items):
            revenue, status = None, "INSUFFICIENT"
            rev_currency = None
        else:
            revenue = sum((r.amount or Decimal("0") for r in items), Decimal("0")).quantize(CENT)
            rev_currency = next(iter(currencies), None)
        cost = costs.get(site_id)
        cost_amount = cost.total if cost else Decimal("0.00")
        cost_currency = cost.currency if cost else None
        cost_status = cost.total_status if cost else "COMPLETE"
        missing_contract = int(uncontracted.get(site_id, 0))
        if missing_contract and status == "COMPLETE":
            status = "PARTIAL"  # le revenu des missions sans contrat n'est pas connu : c'est un minimum
        currency = rev_currency or cost_currency
        margin = percent = None
        reason = None
        margin_status: MarginStatus = "INSUFFICIENT"
        bound: MarginBound | None = None
        if revenue is None:
            reason = "revenu indisponible (tarif manquant, quantité non mesurée ou devises multiples)"
        elif cost_amount is None:
            reason = "coût complet indisponible"
        elif rev_currency and cost_currency and rev_currency != cost_currency:
            reason, currency = "devises différentes : aucune conversion", None
        else:
            margin = (revenue - cost_amount).quantize(CENT)
            margin_status, bound = margin_reliability(status, cost_status, missing_contract)
            percent = (margin * 100 / revenue).quantize(CENT) if revenue else None
            if missing_contract:
                reason = f"{missing_contract} mission(s) terminée(s) sans contrat : revenu non comptabilisé"
        out.append(
            SiteMargin(
                site_id=site_id,
                revenue=revenue,
                revenue_status=status,
                cost=cost_amount,
                cost_status=cost_status,
                currency=currency,
                margin=margin,
                margin_percent=percent,
                margin_status=margin_status,
                margin_bound=bound,
                missions_without_contract=missing_contract,
                not_comparable_reason=reason,
            )
        )
    return out
