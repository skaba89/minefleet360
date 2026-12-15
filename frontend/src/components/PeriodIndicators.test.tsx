import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, read, type Schemas } from "../api/client";
import { costFigure, cycleFigure, evolution, objectiveLine, PeriodIndicators } from "./PeriodIndicators";

let role = "OPS_MANAGER";
let siteId: string | null = null;
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants: [{ role_code: role, scope_type: "TENANT", site_id: null }] }),
}));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ siteId, sites: [] }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const totals = {
  vehicles: 4, service_hours: "2880.00", failures: 2, downtime_hours: "144.00", availability_percent: "95.00", mttr_hours: "12.50",
  mtbf_hours: "1368.00", metered_vehicles: 3, utilization_percent: "61.30", measured_tonnes: "680.00", tonnes_per_operating_hour: "34.20",
};
let replies: Record<string, unknown>;
const paths = () => vi.mocked(read).mock.calls.map(([path]) => path);
const tile = (name: string) => screen.getByText(name).closest("a")!;

beforeEach(() => {
  role = "OPS_MANAGER";
  siteId = null;
  replies = {
    "/maintenance/reliability": { tonnage_visible: true, totals },
    "/dispatch-indicators": { rows: [{ rotations_completed: 3, avg_cycle_seconds: 1200 }, { rotations_completed: 1, avg_cycle_seconds: 2400 }] },
    "/fuel/dashboard": { distributed_liters: "1500.000" },
    "/costs/vehicles": { sites: [{ site_id: "s1", total: "1600000.00", total_status: "ESTIMATED", vehicles: 4, currency: "GNF" }] },
    "/data-quality/report": { checks: [{ status: "TO_REVIEW" }, { status: "CLEAR" }, { status: "NO_DATA" }] },
  };
  vi.mocked(read).mockReset();
  vi.mocked(read).mockImplementation((async (path: string) => {
    const reply = replies[path];
    if (reply instanceof Error) throw reply;
    return reply;
  }) as never);
});
afterEach(cleanup);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><MemoryRouter><PeriodIndicators /></MemoryRouter></QueryClientProvider>);
}

it("affiche les indicateurs de la période et relit tout quand elle change", async () => {
  show();
  await waitFor(() => expect(tile("Disponibilité technique").textContent).toContain("95 %"));
  expect(tile("Temps moyen entre pannes").textContent).toMatch(/1\s368 h2 panne/);
  expect(tile("Productivité").textContent).toContain("34,2 t/h");
  expect(tile("Temps de rotation").textContent).toContain("25 min"); // pondéré : (3 × 20 + 40) / 4
  expect(tile("Carburant distribué").textContent).toMatch(/1\s500 L/);
  expect(tile("Coût d'exploitation").textContent).toMatch(/1\s600\s000 GNF/);
  expect(tile("Données à vérifier").textContent).toContain("1 / 2");
  vi.mocked(read).mockClear();
  fireEvent.change(screen.getByLabelText("Période"), { target: { value: "90" } });
  await waitFor(() => expect(paths()).toHaveLength(5));
});

it("laisse un tiret expliqué quand la donnée manque, jamais un zéro", async () => {
  const empty = Object.fromEntries(Object.keys(totals).map((k) => [k, null]));
  replies = {
    "/maintenance/reliability": { tonnage_visible: true, totals: { ...empty, vehicles: 0, failures: 0, metered_vehicles: 0 } },
    "/dispatch-indicators": { rows: [] },
    "/fuel/dashboard": { distributed_liters: "0" },
    "/costs/vehicles": new ApiError(500, { code: "INTERNAL_ERROR", message_fr: "Erreur interne.", details: null, request_id: null }),
    "/data-quality/report": { checks: [{ status: "NO_DATA" }] },
  };
  show();
  await waitFor(() => expect(tile("Coût d'exploitation").textContent).toContain("Indisponible"));
  await waitFor(() => expect(screen.queryByText("Chargement…")).toBeNull());
  // Les tuiles seulement : le lien « Objectifs par site » de l'en-tête n'en est pas une.
  const values = screen.getAllByRole("link").filter((a) => a.classList.contains("metric-card")).map((a) => a.querySelector("strong")!.textContent);
  expect(values).toHaveLength(9);
  expect(new Set(values)).toEqual(new Set(["—"]));
  expect(tile("Carburant distribué").textContent).toContain("Aucune sortie de cuve enregistrée");
});

it("n'interroge que les modules autorisés", async () => {
  role = "WORKSHOP_CHIEF";
  replies["/maintenance/reliability"] = { tonnage_visible: false, totals: { ...totals, measured_tonnes: null, tonnes_per_operating_hour: null } };
  show();
  await waitFor(() => expect(tile("Disponibilité technique").textContent).toContain("95 %"));
  expect(screen.queryByText("Productivité")).toBeNull();
  expect(paths()).not.toContain("/dispatch-indicators");
  cleanup();
  vi.mocked(read).mockClear();
  role = "DRIVER";
  const { container } = show();
  expect(container.textContent).toBe("");
  expect(read).not.toHaveBeenCalled();
});

it("ne mélange pas les devises et signale un coût incomplet", () => {
  const site = (extra: Partial<Schemas["SiteCost"]>): Schemas["SiteCost"] => ({ site_id: "s", total: "100.00", total_status: "COMPLETE", vehicles: 1, currency: "GNF", ...extra });
  const none = site({ total: "0.00", currency: null });
  const unvalued = site({ total: null, currency: null, total_status: "INSUFFICIENT" });
  expect(costFigure([none])).toEqual({ detail: "Aucune dépense enregistrée" });
  expect(costFigure([unvalued, none]).value).toBeUndefined();
  expect(costFigure([site({}), site({ currency: "EUR" })]).value).toBeUndefined();
  expect(costFigure([site({}), none])).toEqual({ value: "100 GNF", detail: "Dépenses enregistrées", raw: 100, unit: "GNF", digits: 0 });
  expect(costFigure([site({}), unvalued]).raw).toBeUndefined();
  expect(costFigure([site({}), unvalued]).detail).toContain("Minimum");
  expect(cycleFigure([])).toEqual({ detail: "Aucune rotation terminée" });
});

it("compare à la période précédente, contiguë et de même durée, seulement à la demande", async () => {
  const earlier = { ...totals, availability_percent: "93.00", mtbf_hours: null, failures: 0, tonnes_per_operating_hour: "40.00" };
  const asked: Record<string, [string, string][]> = {};
  vi.mocked(read).mockImplementation((async (path: string, options: { query: Record<string, string> }) => {
    const { from, to, period_start, period_end } = options.query;
    const range: [string, string] = [(from ?? period_start)!, (to ?? period_end)!];
    const nth = (asked[path] ??= []).push(range);
    if (nth === 2 && path === "/maintenance/reliability") return { tonnage_visible: true, totals: earlier };
    if (nth === 2 && path === "/fuel/dashboard") return { distributed_liters: "1000" };
    if (nth === 2 && path === "/dispatch-indicators") throw new Error("indisponible");
    return replies[path];
  }) as never);
  show();
  await waitFor(() => expect(tile("Coût d'exploitation").textContent).toMatch(/GNF/));
  expect(paths()).toHaveLength(5);
  fireEvent.click(screen.getByLabelText("Comparer à la période précédente"));
  await waitFor(() => expect(tile("Disponibilité technique").textContent).toContain("+2 point(s) (avant : 93 %)"));
  expect(tile("Temps moyen entre pannes").textContent).toContain("Période précédente : aucune panne signalée");
  expect(tile("Productivité").textContent).toContain("−5,8 t/h, −14,5 % (avant : 40 t/h)");
  await waitFor(() => expect(tile("Carburant distribué").textContent).toContain("+500 L, +50 %"));
  await waitFor(() => expect(tile("Temps de rotation").textContent).toContain("Période précédente indisponible"));
  // La qualité des données contrôle l'état présent : elle n'est pas relue pour le passé.
  expect(asked["/data-quality/report"]).toHaveLength(1);
  expect(tile("Données à vérifier").textContent).toContain("Constat actuel, sans comparaison");
  for (const path of ["/maintenance/reliability", "/dispatch-indicators", "/fuel/dashboard", "/costs/vehicles"]) {
    const [current, previous] = asked[path]!;
    expect(previous![1]).toBe(current![0]);
    expect(Date.parse(previous![1]) - Date.parse(previous![0])).toBe(Date.parse(current![1]) - Date.parse(current![0]));
  }
});

it("n'invente pas d'évolution sans référence valide", () => {
  const liters = (raw: number) => ({ value: `${raw} L`, raw, unit: "L", digits: 0, detail: "" });
  expect(evolution(liters(5), { detail: "Aucune sortie" })).toBe("Période précédente : aucune sortie");
  expect(evolution({ detail: "Aucune sortie" }, liters(5))).toBe("Pas de comparaison (avant : 5 L)");
  expect(evolution({ value: "9 GNF", detail: "Minimum" }, { value: "5 GNF", raw: 5, unit: "GNF", detail: "" })).toContain("données incomplètes");
  expect(evolution({ value: "9 EUR", raw: 9, unit: "EUR", detail: "" }, { value: "5 GNF", raw: 5, unit: "GNF", detail: "" })).toContain("unités différentes");
  // Référence nulle : écart absolu seulement. Écart nul : sans signe.
  expect(evolution(liters(5), liters(0))).toBe("+5 L (avant : 0 L)");
  expect(evolution(liters(5), liters(5))).toBe("0 L, 0 % (avant : 5 L)");
});

type Evaluation = Schemas["IndicatorEvaluation"];
const objective = (extra: Partial<Schemas["ObjectiveVersion"]>): Schemas["ObjectiveVersion"] => ({
  site_objective_id: "o1", site_id: "s1", indicator: "TECHNICAL_AVAILABILITY", version: 1, action: "DEFINE", target_value: "90.000",
  unit: "%", direction: "INCREASE", period_days: null, valid_from: "2026-11-01T00:00:00Z", valid_until: null, reason: "Cible fictive",
  created_by: "u1", created_by_name: "Nom-Test", created_at: "2026-11-01T00:00:00Z", ...extra,
});
const defined = (extra: Partial<Schemas["ObjectiveVersion"]> = {}): Evaluation =>
  ({ indicator: extra.indicator ?? "TECHNICAL_AVAILABILITY", status: "DEFINED", objective: objective(extra), in_force_at_end: objective(extra) });

it("écart à l'objectif : valeur, cible et écart, sans jugement ni valeur inventée", () => {
  const percent = { value: "95 %", raw: 95, unit: "%", digits: 1, detail: "" };
  expect(objectiveLine(percent, undefined, 30)).toBeNull();
  expect(objectiveLine(percent, { indicator: "TECHNICAL_AVAILABILITY", status: "NOT_DEFINED", objective: null, in_force_at_end: null }, 30)).toBe("Objectif non défini");
  expect(objectiveLine(percent, { indicator: "TECHNICAL_AVAILABILITY", status: "CHANGED_DURING_PERIOD", objective: null, in_force_at_end: null }, 30))
    .toBe("Objectif modifié pendant la période : pas d'écart");
  expect(objectiveLine(percent, { indicator: "TECHNICAL_AVAILABILITY", status: "CHANGED_DURING_PERIOD", objective: null, in_force_at_end: objective({ target_value: "93" }) }, 30))
    .toBe("Objectif modifié pendant la période : pas d'écart (en vigueur à la fin : 93 % (hausse souhaitée))");
  expect(objectiveLine(percent, defined(), 30)).toBe("Objectif : 90 % (hausse souhaitée) ; écart : +5 point(s)");
  const hours = { value: "12,5 h", raw: 12.5, unit: "h", digits: 1, detail: "" };
  expect(objectiveLine(hours, defined({ indicator: "MTTR", unit: "h", target_value: "14", direction: "DECREASE" }), 7))
    .toBe("Objectif : 14 h (baisse souhaitée) ; écart : −1,5 h");
  // Donnée absente, coût minimum, devise différente : aucun écart.
  expect(objectiveLine({ detail: "Aucune panne clôturée" }, defined({ unit: "h" }), 30)).toContain("pas d'écart : donnée absente");
  expect(objectiveLine({ value: "9 GNF", detail: "Minimum" }, defined({ unit: "GNF", period_days: 30 }), 30)).toContain("données incomplètes");
  const cost = { value: "100 GNF", raw: 100, unit: "GNF", digits: 0, detail: "" };
  expect(objectiveLine(cost, defined({ indicator: "OPERATING_COST", unit: "USD", target_value: "80", period_days: 30, direction: "DECREASE" }), 30))
    .toBe("Objectif : 80 USD sur 30 jours (baisse souhaitée) ; pas d'écart : unités différentes");
  // Un total fixé sur 30 jours ne se compare pas à 7 jours.
  expect(objectiveLine(cost, defined({ indicator: "OPERATING_COST", unit: "GNF", target_value: "80", period_days: 30 }), 7))
    .toBe("Objectif : 80 GNF sur 30 jours (hausse souhaitée) ; pas d'écart sur 7 jours");
  expect(objectiveLine(cost, defined({ indicator: "OPERATING_COST", unit: "GNF", target_value: "80", period_days: 7 }), 7))
    .toBe("Objectif : 80 GNF sur 7 jours (hausse souhaitée) ; écart : +20 GNF");
});

it("affiche les objectifs du site choisi, et seulement par site", async () => {
  siteId = "s1";
  replies["/sites/{site_id}/objectives/evaluation"] = {
    site_id: "s1", period_start: "", period_end: "",
    indicators: [
      defined(),
      { indicator: "MTTR", status: "NOT_DEFINED", objective: null, in_force_at_end: null },
      { indicator: "CYCLE_TIME", status: "CHANGED_DURING_PERIOD", objective: null, in_force_at_end: null },
      defined({ indicator: "OPERATING_COST", unit: "USD", target_value: "1000", period_days: 30, direction: "DECREASE" }),
    ],
  };
  show();
  await waitFor(() => expect(tile("Disponibilité technique").textContent).toContain("Objectif : 90 % (hausse souhaitée) ; écart : +5 point(s)"));
  expect(tile("Délai de remise en service").textContent).toContain("Objectif non défini");
  await waitFor(() => expect(tile("Temps de rotation").textContent).toContain("Objectif modifié pendant la période : pas d'écart"));
  await waitFor(() => expect(tile("Coût d'exploitation").textContent).toContain("pas d'écart : unités différentes"));
  // Indicateur absent de la réponse (non lisible) ou sans objectif possible : aucune ligne.
  expect(tile("Carburant distribué").textContent).not.toContain("Objectif");
  expect(tile("Données à vérifier").textContent).not.toContain("Objectif");
  const call = vi.mocked(read).mock.calls.find(([path]) => path === "/sites/{site_id}/objectives/evaluation")!;
  const options = call[1] as { path: Record<string, string>; query: Record<string, string> };
  expect(options.path).toEqual({ site_id: "s1" });
  const reliability = vi.mocked(read).mock.calls.find(([path]) => path === "/maintenance/reliability")!;
  expect(options.query).toEqual({ from: (reliability[1] as { query: Record<string, string> }).query.from, to: (reliability[1] as { query: Record<string, string> }).query.to });
});

it("sans site choisi, aucun objectif n'est lu ni supposé", async () => {
  show();
  await waitFor(() => expect(tile("Disponibilité technique").textContent).toContain("95 %"));
  expect(screen.getByText(/choisissez un site/)).toBeTruthy();
  expect(paths()).not.toContain("/sites/{site_id}/objectives/evaluation");
  expect(tile("Disponibilité technique").textContent).not.toContain("Objectif");
});
