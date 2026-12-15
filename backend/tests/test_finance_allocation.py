"""Moteur de répartition analytique des coûts et marge par contrat (lot 11, FINAL99 phase 7).

Jeux de référence calculés à la main (détail dans chaque test), propriétés (conservation au centime,
invariance à l'ordre, aucun négatif), cas limites. Montants FICTIFS : ils vérifient l'arithmétique,
pas une performance.
"""

import random
from decimal import Decimal
from fractions import Fraction

import pytest

from app.finance.allocation import (
    DRIVERS,
    NO_CONTRACT,
    Activity,
    AllocationResult,
    CostItem,
    Driver,
    Method,
    RevenueFact,
    VehicleTotals,
    allocate,
    conserved,
    contract_margins,
    split_cents,
)

D = Decimal
TONNES = Method.of({"TONNES": 1})
HOURS = Method.of({"HOURS": 1})


def _fuel(amount: str | None, *, vehicle: str = "V1", status: str = "COMPLETE", **keys: str) -> CostItem:
    return CostItem(
        source_id=keys.pop("source_id", f"fuel/{vehicle}"),
        component="FUEL",
        amount=D(amount) if amount is not None else None,
        currency=keys.pop("currency", "GNF") if amount is not None else None,
        status=status,  # type: ignore[arg-type]
        vehicle_id=vehicle,
        site_id=keys.pop("site_id", "S1"),
        **keys,
    )


def _mission(
    mission: str, contract: str | None, *, vehicle: str = "V1", site: str = "S1", **q: str
) -> Activity:
    return Activity(mission, contract, vehicle, site, **{k: D(v) for k, v in q.items()})


def _by_target(result: AllocationResult) -> dict[str, Decimal]:
    out: dict[str, Decimal] = {}
    for line in result.lines:
        out[line.target] = out.get(line.target, D("0")) + line.amount
    return out


# --- Jeux de référence calculés à la main -----------------------------------------------------------------


def test_prorata_of_tonnes_with_a_mission_without_contract() -> None:
    """1 000,00 GNF de carburant de V1 ; tonnes : C1 30, C2 20, sans contrat 50 (total 100).

    C1 = 1 000 × 30/100 = 300,00 ; C2 = 200,00 ; SANS_CONTRAT = 500,00. Rien de non affecté.
    """
    activity = [
        _mission("M1", "C1", tonnes="30"),
        _mission("M2", "C2", tonnes="20"),
        _mission("M3", None, tonnes="50"),
    ]
    result = allocate([_fuel("1000.00")], activity, TONNES)
    assert _by_target(result) == {"C1": D("300.00"), "C2": D("200.00"), NO_CONTRACT: D("500.00")}
    assert result.unallocated == () and conserved(result)
    (c1,) = [ln for ln in result.lines if ln.target == "C1"]
    assert (c1.source_id, c1.rule, c1.missions) == ("fuel/V1", "PRORATA_VEHICLE", ("M1",))
    assert c1.basis[0].target_quantity == D("30") and c1.basis[0].pool_quantity == D("100")


def test_rounding_residue_goes_to_the_largest_remainder_then_the_smallest_key() -> None:
    """100,00 GNF en trois parts égales : 33,333… chacune ; 3 × 33,33 = 99,99.

    Le centime restant va au plus fort reste ; à égalité, à la plus petite clé (« C1 ») : 33,34 puis 33,33.
    """
    activity = [_mission(f"M{i}", f"C{i}", tonnes="10") for i in (3, 1, 2)]
    result = allocate([_fuel("100.00")], activity, TONNES)
    assert _by_target(result) == {"C1": D("33.34"), "C2": D("33.33"), "C3": D("33.33")}
    assert result.totals[0].source == result.totals[0].allocated == D("100.00")


def test_weighted_combination_of_hours_and_tonnes() -> None:
    """1 200,00 GNF ; M1 (C1) : 6 h et 10 t ; M2 (C2) : 2 h et 30 t.

    Poids 1 (heures) et 3 (tonnes) : C1 = (1 × 6/8 + 3 × 10/40) / 4 = 0,375 → 450,00 ; C2 = 0,625 → 750,00.
    Poids égaux : C1 = (6/8 + 10/40) / 2 = 0,5 → 600,00 ; C2 = 600,00.
    """
    activity = [_mission("M1", "C1", hours="6", tonnes="10"), _mission("M2", "C2", hours="2", tonnes="30")]
    weighted = allocate([_fuel("1200.00")], activity, Method.of({"HOURS": 1, "TONNES": 3}))
    assert _by_target(weighted) == {"C1": D("450.00"), "C2": D("750.00")}
    even = allocate([_fuel("1200.00")], activity, Method.of({"HOURS": "0.5", "TONNES": "0.5"}))
    assert _by_target(even) == {"C1": D("600.00"), "C2": D("600.00")}
    assert [b.driver for b in weighted.lines[0].basis] == ["HOURS", "TONNES"]


def test_direct_assignment_comes_first_and_can_be_disabled() -> None:
    """OT lié à la mission M2 (C2) : 250,00 directement à C2 ; facture liée au contrat C9 : 80,00 à C9.

    Sans affectation directe, les 250,00 suivent V1 au prorata des tonnes : C1 30/50 → 150,00 ; C2 100,00.
    """
    activity = [_mission("M1", "C1", tonnes="30"), _mission("M2", "C2", tonnes="20")]
    costs = [
        CostItem("ot/1", "PARTS", D("250.00"), "GNF", mission_id="M2", vehicle_id="V1"),
        CostItem("facture/9", "SUBCONTRACTING", D("80.00"), "GNF", contract_id="C9"),
    ]
    direct = allocate(costs, activity, TONNES)
    assert _by_target(direct) == {"C2": D("250.00"), "C9": D("80.00")}
    assert {ln.rule for ln in direct.lines} == {"DIRECT_MISSION", "DIRECT_CONTRACT"}
    spread = allocate(costs, activity, Method.of({"TONNES": 1}, direct=False))
    assert _by_target(spread) == {"C1": D("150.00"), "C2": D("100.00")}
    assert [(u.source_id, u.reason) for u in spread.unallocated] == [("facture/9", "NO_KEY")]
    assert conserved(spread) and spread.totals[0].unallocated == D("80.00")


def test_idle_hours_stay_unallocated_when_the_method_does_not_absorb_them() -> None:
    """1 000,00 GNF ; V1 a tourné 10 h dont 6 h pour C1 et 2 h pour C2 : 2 h hors mission.

    Absorption : C1 = 6/8 → 750,00 ; C2 = 250,00. Sans absorption : C1 = 6/10 → 600,00 ; C2 = 200,00 ; 200,00
    restent non affectés (motif IDLE).
    """
    activity = [_mission("M1", "C1", hours="6"), _mission("M2", "C2", hours="2")]
    totals = [VehicleTotals("V1", hours=D("10"))]
    absorbed = allocate([_fuel("1000.00")], activity, HOURS, vehicle_totals=totals)
    assert _by_target(absorbed) == {"C1": D("750.00"), "C2": D("250.00")}
    idle = allocate(
        [_fuel("1000.00")], activity, Method.of({"HOURS": 1}, absorb_idle=False), vehicle_totals=totals
    )
    assert _by_target(idle) == {"C1": D("600.00"), "C2": D("200.00")}
    assert [(u.reason, u.amount) for u in idle.unallocated] == [("IDLE", D("200.00"))]
    # Tonnes et rotations n'existent pas hors mission : pas de part « hors mission » pour elles.
    rot = [_mission("M1", "C1", rotations="3"), _mission("M2", "C2", rotations="1")]
    assert _by_target(allocate([_fuel("100.00")], rot, Method.of({"ROTATIONS": 1}, absorb_idle=False))) == {
        "C1": D("75.00"),
        "C2": D("25.00"),
    }


def test_site_level_cost_is_spread_over_the_whole_site() -> None:
    """Frais de site de 90,00 sans engin : M1 (C1) 2 rotations, M2 (C2) 1 rotation → 60,00 et 30,00."""
    activity = [_mission("M1", "C1", rotations="2"), _mission("M2", "C2", vehicle="V2", rotations="1")]
    item = CostItem("frais/S1", "OVERHEAD", D("90.00"), "GNF", site_id="S1")
    result = allocate([item], activity, Method.of({"ROTATIONS": 1}))
    assert _by_target(result) == {"C1": D("60.00"), "C2": D("30.00")}
    assert {ln.rule for ln in result.lines} == {"PRORATA_SITE"}


def test_contract_margins_complete_provisional_and_insufficient() -> None:
    """Coûts : C1 600,00 complet ; C2 200,00 complet ; C3 200,00 partiel (minimum) ; C4 100,00 partiel.

    - C1 : revenu complet 1 000,00 → marge 400,00, COMPLETE ;
    - C2 : revenu partiel 300,00 (minimum), sans maximum → marge ≥ 300 − 200 = 100,00, PROVISIONAL ;
    - C3 : revenu complet 500,00, coût minimum 200,00 → marge ≤ 300,00, PROVISIONAL ;
    - C4 : revenu partiel et coût partiel → aucune borne : INSUFFICIENT ;
    - C5 : revenu partiel 300,00 avec maximum 450,00, coût complet 200,00 → marge entre 100,00 et 250,00.
    """
    costs = [
        CostItem("c1", "FUEL", D("600.00"), "GNF", contract_id="C1"),
        CostItem("c2", "FUEL", D("200.00"), "GNF", contract_id="C2"),
        CostItem("c3", "PARTS", D("200.00"), "GNF", status="PARTIAL", contract_id="C3"),
        CostItem("c4", "PARTS", D("100.00"), "GNF", status="PARTIAL", contract_id="C4"),
        CostItem("c5", "FUEL", D("200.00"), "GNF", contract_id="C5"),
    ]
    revenues = [
        RevenueFact("C1", D("1000.00"), "GNF", "COMPLETE"),
        RevenueFact("C2", D("300.00"), "GNF", "PARTIAL"),
        RevenueFact("C3", D("500.00"), "GNF", "COMPLETE"),
        RevenueFact("C4", D("300.00"), "GNF", "PARTIAL"),
        RevenueFact("C5", D("300.00"), "GNF", "PARTIAL", upper=D("450.00")),
    ]
    m = {x.contract_id: x for x in contract_margins(allocate(costs, [], TONNES), revenues)}
    assert (m["C1"].status, m["C1"].margin) == ("COMPLETE", D("400.00"))
    assert (m["C2"].status, m["C2"].margin, m["C2"].margin_min, m["C2"].margin_max) == (
        "PROVISIONAL",
        None,
        D("100.00"),
        None,
    )
    assert (m["C3"].status, m["C3"].margin_min, m["C3"].margin_max) == ("PROVISIONAL", None, D("300.00"))
    assert m["C4"].status == "INSUFFICIENT" and m["C4"].margin_min is m["C4"].margin_max is None
    assert (m["C5"].margin_min, m["C5"].margin_max) == (D("100.00"), D("250.00"))
    assert m["C1"].cost_sources == ("c1",)


def test_estimated_costs_make_an_estimated_margin() -> None:
    costs = [CostItem("fuel", "FUEL", D("100.00"), "GNF", status="ESTIMATED", contract_id="C1")]
    (margin,) = contract_margins(
        allocate(costs, [], TONNES), [RevenueFact("C1", D("150.00"), "GNF", "COMPLETE")]
    )
    assert (margin.status, margin.margin, margin.cost_estimated) == ("ESTIMATED", D("50.00"), True)


# --- Devises ------------------------------------------------------------------------------------------------


def test_currencies_are_never_mixed() -> None:
    """V1 : 100,00 GNF et 10,00 USD ; C1 seul client. Totaux conservés PAR devise ; marge de C1 refusée."""
    costs = [_fuel("100.00"), _fuel("10.00", currency="USD", source_id="fuel-usd/V1")]
    result = allocate(costs, [_mission("M1", "C1", tonnes="5")], TONNES)
    assert [(t.currency, t.source, t.allocated) for t in result.totals] == [
        ("GNF", D("100.00"), D("100.00")),
        ("USD", D("10.00"), D("10.00")),
    ]
    (margin,) = contract_margins(result, [RevenueFact("C1", D("500.00"), "GNF", "COMPLETE")])
    assert margin.status == "INSUFFICIENT" and margin.margin is None and margin.cost is None
    assert "plusieurs devises" in " ".join(margin.reasons)


def test_revenue_and_cost_in_different_currencies_are_not_compared() -> None:
    result = allocate([_fuel("100.00")], [_mission("M1", "C1", tonnes="5")], TONNES)
    (margin,) = contract_margins(result, [RevenueFact("C1", D("500.00"), "USD", "COMPLETE")])
    assert margin.status == "INSUFFICIENT" and margin.currency is None
    assert "devises différentes" in " ".join(margin.reasons)


# --- Cas limites --------------------------------------------------------------------------------------------


def test_edge_cases_are_explicitly_unallocated() -> None:
    activity = [
        _mission("M1", "C1", vehicle="V1", tonnes="0"),
        _mission("M2", "C2", vehicle="V2", tonnes="4", hours="1"),
        _mission("M3", "C3", vehicle="V2", tonnes="6"),  # heures inconnues
    ]
    costs = [
        _fuel("10.00", vehicle="V1"),  # base nulle
        _fuel("20.00", vehicle="V9"),  # engin sans mission
        CostItem("orphan", "OVERHEAD", D("5.00"), "GNF"),  # aucune clé
        CostItem("ot/x", "PARTS", D("7.00"), "GNF", mission_id="MX"),  # mission inconnue
    ]
    reasons = {u.source_id: u.reason for u in allocate(costs, activity, TONNES).unallocated}
    assert reasons == {
        "fuel/V1": "ZERO_BASE",
        "fuel/V9": "NO_ACTIVITY",
        "orphan": "NO_KEY",
        "ot/x": "UNKNOWN_MISSION",
    }
    hours = allocate([_fuel("10.00", vehicle="V2")], activity, HOURS)
    assert [u.reason for u in hours.unallocated] == ["INCOMPLETE_BASE"] and hours.lines == ()
    no_total = allocate(
        [_fuel("10.00", vehicle="V2")], activity[1:2], Method.of({"HOURS": 1}, absorb_idle=False)
    )
    assert [u.reason for u in no_total.unallocated] == ["INCOMPLETE_BASE"]
    inconsistent = allocate(
        [_fuel("10.00", vehicle="V2")],
        activity[1:2],
        Method.of({"HOURS": 1}, absorb_idle=False),
        vehicle_totals=[VehicleTotals("V2", hours=D("0.5"))],
    )
    assert [u.reason for u in inconsistent.unallocated] == ["INCONSISTENT_BASE"]


def test_costs_without_contract_and_contract_without_cost() -> None:
    """Engin qui ne sert que des missions sans contrat ; contrat qui a un revenu mais aucun coût affecté."""
    result = allocate([_fuel("40.00")], [_mission("M1", None, tonnes="3")], TONNES)
    margins = {
        m.contract_id: m for m in contract_margins(result, [RevenueFact("C7", D("90.00"), "GNF", "COMPLETE")])
    }
    assert margins[NO_CONTRACT].cost == D("40.00") and margins[NO_CONTRACT].status == "INSUFFICIENT"
    assert (margins["C7"].cost, margins["C7"].margin, margins["C7"].status) == (
        D("0.00"),
        D("90.00"),
        "COMPLETE",
    )
    assert "aucun coût affecté par la méthode" in margins["C7"].reasons


def test_empty_period() -> None:
    result = allocate([], [], TONNES)
    assert (result.lines, result.unallocated, result.unvalued, result.totals) == ((), (), (), ())
    assert contract_margins(result, []) == []


def test_unvalued_cost_makes_its_targets_incomplete() -> None:
    """Carburant de V1 sans prix (INSUFFICIENT) : aucun montant ; le coût de C1 n'est plus qu'un minimum."""
    activity = [_mission("M1", "C1", tonnes="1")]
    costs = [
        _fuel(None, status="INSUFFICIENT"),
        CostItem("ot/1", "PARTS", D("10.00"), "GNF", vehicle_id="V1"),
    ]
    result = allocate(costs, activity, TONNES)
    assert [(u.source_id, u.targets) for u in result.unvalued] == [("fuel/V1", ("C1",))]
    assert result.totals[0].source == D("10.00") and conserved(result)
    (margin,) = contract_margins(result, [RevenueFact("C1", D("50.00"), "GNF", "COMPLETE")])
    assert (margin.status, margin.margin_min, margin.margin_max) == ("PROVISIONAL", None, D("40.00"))
    assert "fuel/V1" in margin.cost_sources


def test_revenue_insufficient_gives_insufficient_margin() -> None:
    result = allocate([CostItem("c", "FUEL", D("1.00"), "GNF", contract_id="C1")], [], TONNES)
    (margin,) = contract_margins(
        result, [RevenueFact("C1", None, None, "INSUFFICIENT", missing=("aucun tarif",))]
    )
    assert margin.status == "INSUFFICIENT" and "aucun tarif" in margin.reasons


def test_source_amounts_are_rounded_half_even_to_the_cent() -> None:
    """Une ligne source de 0,125 est arrondie à 0,12 (demi-pair) ; 0,135 à 0,14. Le total source suit."""
    costs = [
        CostItem("a", "FUEL", D("0.125"), "GNF", contract_id="C1"),
        CostItem("b", "FUEL", D("0.135"), "GNF", contract_id="C1"),
    ]
    assert allocate(costs, [], TONNES).totals[0].source == D("0.26")


def test_negative_credit_is_spread_with_its_sign() -> None:
    activity = [_mission("M1", "C1", tonnes="1"), _mission("M2", "C2", tonnes="2")]
    result = allocate([_fuel("-10.00")], activity, TONNES)
    assert _by_target(result) == {"C1": D("-3.33"), "C2": D("-6.67")} and conserved(result)


@pytest.mark.parametrize(
    ("costs", "activity", "method", "message"),
    [
        ([], [], Method.of({"TONNES": 0}), "au moins un inducteur"),
        ([], [], Method.of({"TONNES": -1}), "négatif"),
        ([], [_mission("M1", "C1", tonnes="-1")], TONNES, "négative"),
        ([], [_mission("M1", "C1"), _mission("M1", "C2")], TONNES, "en double"),
        ([_fuel("1.00"), _fuel("2.00")], [], TONNES, "en double"),
        ([CostItem("x", "FUEL", D("1.00"), None)], [], TONNES, "sans devise"),
        ([CostItem("x", "FUEL", D("1.00"), "GNF", status="INSUFFICIENT")], [], TONNES, "insuffisante"),
    ],
)
def test_invalid_inputs_are_refused(
    costs: list[CostItem], activity: list[Activity], method: Method, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        allocate(costs, activity, method)


def test_invalid_revenues_are_refused() -> None:
    empty = allocate([], [], TONNES)
    with pytest.raises(ValueError, match="en double"):
        contract_margins(empty, [RevenueFact("C1", D("1"), "GNF", "COMPLETE")] * 2)
    with pytest.raises(ValueError, match="borne haute"):
        contract_margins(empty, [RevenueFact("C1", D("10"), "GNF", "PARTIAL", upper=D("5"))])


def test_split_cents_is_exact_and_refuses_bad_shares() -> None:
    thirds = {"a": Fraction(1, 3), "b": Fraction(1, 3), "c": Fraction(1, 3)}
    assert split_cents(100, thirds) == {"a": 34, "b": 33, "c": 33}
    assert split_cents(-100, thirds) == {"a": -34, "b": -33, "c": -33}
    with pytest.raises(ValueError):
        split_cents(100, {"a": Fraction(1, 2)})


# --- Propriétés (jeux aléatoires à graine fixe, sans dépendance supplémentaire) -----------------------------


def _random_case(rng: random.Random) -> tuple[list[CostItem], list[Activity], list[VehicleTotals], Method]:
    vehicles = [f"V{i}" for i in range(rng.randint(1, 4))]
    contracts = [f"C{i}" for i in range(rng.randint(1, 4))]
    activity = []
    for i in range(rng.randint(0, 8)):
        q = {
            d: str(rng.choice([0, 1, 2, 3, 7, 11]) * rng.choice([D("1"), D("0.5"), D("1.3")]))
            for d in ("hours", "km", "tonnes", "rotations")
        }
        activity.append(
            _mission(
                f"M{i}",
                rng.choice([*contracts, None]),
                vehicle=rng.choice(vehicles),
                site=rng.choice(["S1", "S2"]),
                **q,
            )
        )
    costs = []
    for i in range(rng.randint(0, 10)):
        keys: dict[str, str] = {}
        roll = rng.random()
        if roll < 0.15:
            keys["contract_id"] = rng.choice(contracts)
        elif roll < 0.3 and activity:
            keys["mission_id"] = rng.choice(activity).mission_id
        elif roll < 0.85:
            keys["vehicle_id"] = rng.choice([*vehicles, "V-idle"])
        elif roll < 0.95:
            keys["site_id"] = rng.choice(["S1", "S2", "S3"])
        amount = D(rng.randint(0, 10_000_000)) / D(rng.choice([1, 100, 1000]))
        costs.append(
            CostItem(
                f"src{i}",
                rng.choice(["FUEL", "PARTS"]),
                amount,
                rng.choice(["GNF", "GNF", "USD"]),
                contract_id=keys.get("contract_id"),
                mission_id=keys.get("mission_id"),
                vehicle_id=keys.get("vehicle_id"),
                site_id=keys.get("site_id"),
            )
        )
    totals = [VehicleTotals(v, hours=D(rng.randint(20, 60)), km=D(rng.randint(20, 60))) for v in vehicles]
    drivers: list[Driver] = rng.sample(list(DRIVERS), rng.randint(1, 4))
    method = Method.of(
        {d: rng.randint(1, 5) for d in drivers}, direct=rng.random() < 0.8, absorb_idle=rng.random() < 0.5
    )
    return costs, activity, totals, method


@pytest.mark.parametrize("seed", range(200))
def test_properties_conservation_order_invariance_no_unexpected_negative(seed: int) -> None:
    rng = random.Random(seed)
    costs, activity, totals, method = _random_case(rng)
    result = allocate(costs, activity, method, vehicle_totals=totals)
    assert conserved(result)
    # Conservation ligne à ligne : chaque source est entièrement retrouvée (affectée + non affectée).
    for item in costs:
        found = sum((ln.amount for ln in result.lines if ln.source_id == item.source_id), D("0")) + sum(
            (u.amount for u in result.unallocated if u.source_id == item.source_id), D("0")
        )
        assert found == item.amount.quantize(D("0.01")), item  # type: ignore[union-attr]
    assert all(ln.amount > 0 for ln in result.lines) and all(u.amount > 0 for u in result.unallocated)
    # Invariance à l'ordre des entrées.
    shuffled = allocate(
        rng.sample(costs, len(costs)),
        rng.sample(activity, len(activity)),
        method,
        vehicle_totals=totals[::-1],
    )
    assert shuffled == result
    # Marges : jamais de marge exacte quand le coût ou le revenu n'est qu'un minimum.
    revenues = [
        RevenueFact(c, D(rng.randint(0, 10**6)), "GNF", rng.choice(["COMPLETE", "PARTIAL"]))
        for c in sorted({ln.target for ln in result.lines} - {NO_CONTRACT})
    ]
    for m in contract_margins(result, revenues):
        if m.status in ("COMPLETE", "ESTIMATED"):
            assert m.revenue is not None and m.cost is not None and m.margin == m.revenue - m.cost
        else:
            assert m.margin is None
        if m.margin_min is not None and m.margin_max is not None:
            assert m.margin_min <= m.margin_max
