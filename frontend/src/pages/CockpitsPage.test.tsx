import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { cardObjective, cardValue, CockpitsPage } from "./CockpitsPage";

let grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null as string | null }];
let siteId: string | null = "s1";
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId, sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

type Card = Schemas["CardOut"];
const card = (extra: Partial<Card>): Card => ({
  code: "TECHNICAL_AVAILABILITY", title: "Disponibilité technique", module: "maintenance", status: "OK", value: "87.5", unit: "%",
  digits: 1, comparable: true, detail: "3 engin(s)", definition: "Définition fictive", source: "GET /maintenance/reliability → totals.availability_percent",
  period: "PERIOD", link: "/atelier/fiabilite", objective: null, ...extra,
});
const objective: Schemas["IndicatorEvaluation"] = {
  indicator: "TECHNICAL_AVAILABILITY", status: "DEFINED", in_force_at_end: null,
  objective: {
    site_objective_id: "o1", site_id: "s1", indicator: "TECHNICAL_AVAILABILITY", version: 1, action: "DEFINE", target_value: "90.000",
    unit: "%", direction: "INCREASE", period_days: null, valid_from: "2026-10-01T00:00:00Z", valid_until: null, reason: "Cible fictive",
    created_by: "u1", created_by_name: "Nom-Test", created_at: "2026-10-01T00:00:00Z",
  },
};
const reply = (extra: Partial<Schemas["CockpitOut"]> = {}): Schemas["CockpitOut"] => ({
  available: [{ code: "DIRECTION", title: "Direction" }, { code: "FINANCE", title: "Finance" }],
  cockpit: "DIRECTION", title: "Direction", site_id: "s1", period_days: 30,
  period_start: "2026-11-18T10:00:00Z", period_end: "2026-12-18T10:00:00Z", objectives: "AVAILABLE", hidden_cards: 0,
  cards: [
    card({ objective }),
    card({ code: "OPERATING_COST", title: "Coût d'exploitation", status: "PARTIAL", value: "1200000", unit: "GNF", digits: 0, comparable: false, detail: "Minimum" }),
    card({ code: "CONTRACT_MARGIN", title: "Marge par contrat", status: "METHOD_NOT_VALIDATED", value: null, unit: null, comparable: false, period: "NONE", detail: "Méthode non validée : aucun chiffre affiché" }),
    card({ code: "MTBF", title: "Temps moyen entre pannes", status: "NO_DATA", value: null, unit: null, comparable: false, detail: "Aucune panne signalée" }),
  ],
  ...extra,
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><CockpitsPage /></MemoryRouter></QueryClientProvider>);
  return client;
}

beforeEach(() => vi.mocked(read).mockResolvedValue(reply() as never));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
  siteId = "s1";
});

it("affiche chaque carte avec sa valeur, sa source, et l'écart à l'objectif seulement sur une valeur exacte", async () => {
  const client = show();
  await screen.findByText("Disponibilité technique");
  const tile = async (code: string) => within(document.querySelector(`[data-card="${code}"]`) as HTMLElement);
  const availability = await tile("TECHNICAL_AVAILABILITY");
  expect(availability.getByText("87,5 %")).toBeTruthy();
  expect(availability.getByText("Objectif : 90 % (hausse souhaitée) ; écart : −2,5 point(s)")).toBeTruthy();
  expect(availability.getByText(/Source : GET \/maintenance\/reliability/)).toBeTruthy();
  const cost = await tile("OPERATING_COST");
  expect(cost.getByText(/^≥ 1\s200\s000 GNF$/)).toBeTruthy();
  const margin = await tile("CONTRACT_MARGIN");
  expect(margin.getByText("Méthode non validée")).toBeTruthy();
  expect((await tile("MTBF")).getByText("—")).toBeTruthy();
  expect(vi.mocked(read).mock.calls[0]).toEqual(["/cockpits", { query: { cockpit: undefined, site_id: "s1", period_days: 30 } }]);
  client.clear();
});

it("change de cockpit et de période en relisant le serveur", async () => {
  const client = show();
  fireEvent.change(await screen.findByLabelText("Cockpit"), { target: { value: "FINANCE" } });
  await waitFor(() => expect(vi.mocked(read)).toHaveBeenCalledWith("/cockpits", { query: { cockpit: "FINANCE", site_id: "s1", period_days: 30 } }));
  fireEvent.change(screen.getByLabelText("Période"), { target: { value: "7" } });
  await waitFor(() => expect(vi.mocked(read)).toHaveBeenCalledWith("/cockpits", { query: { cockpit: "FINANCE", site_id: "s1", period_days: 7 } }));
  client.clear();
});

it("signale les cartes masquées et l'absence d'objectif sans site", async () => {
  vi.mocked(read).mockResolvedValue(reply({ hidden_cards: 2, objectives: "SITE_REQUIRED", site_id: null }) as never);
  siteId = null;
  const client = show();
  expect(await screen.findByText(/2 carte\(s\) de ce cockpit masquée\(s\)/)).toBeTruthy();
  expect(screen.getByText(/choisissez un site pour voir objectifs et écarts/)).toBeTruthy();
  client.clear();
});

it("refuse l'accès sans la permission et ne lit rien", () => {
  grants = [{ role_code: "HR", scope_type: "TENANT", site_id: null }];
  show();
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});

it("un minimum ou une donnée absente ne donne jamais d'écart chiffré", () => {
  const partial = card({ status: "PARTIAL", comparable: false, objective });
  expect(cardObjective(partial, 30)).toBe("Objectif : 90 % (hausse souhaitée) ; pas d'écart : données incomplètes");
  const missing = card({ status: "NO_DATA", value: null, comparable: false, objective });
  expect(cardObjective(missing, 30)).toBe("Objectif : 90 % (hausse souhaitée) ; pas d'écart : donnée absente");
  expect(cardValue(card({ status: "METHOD_NOT_VALIDATED", value: "5" }))).toBe("Méthode non validée");
});
