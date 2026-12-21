import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { binaryRequest, read } from "../api/client";
import { ANALYTICS_FACTS, AnalyticsPanel, formatCell, type AnalyticsFact } from "./AnalyticsPanel";

let grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null as string | null }];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  binaryRequest: vi.fn(),
}));

const page = (items: Record<string, unknown>[]) => ({
  fact: "production",
  items,
  total: items.length,
  page: 1,
  page_size: 50,
  period_from: "2026-11-22",
  period_to: "2026-12-21",
  site_id: "s1",
  limits: ["Pesées corrigées comptées une seule fois (limite fictive)"],
  freshness: { computed_at: "2026-12-21T10:00:00Z", last_source_at: "2026-12-21T09:30:00Z", materialized: false },
  provenance: { grain: "site × jour local × matière", day_basis: "jour local du déchargement", source: "mart_site_production_day", source_kind: "VIEW", source_tables: [], migration: "0115", reconciles_with: "", rule_version: "v1" },
});

const production = {
  day: "2026-12-20", site_code: "MINE", site_id: "s1", material_code: "BAUXITE", material_id: "m1", rotations_completed: 12,
  measured_rotations: 10, measured_net_kg: 361250, pending_rotations: 1, pending_net_kg: 0, unweighed_rotations: 1,
  overload_tickets: 0, cycle_seconds_total: "21600", rule_version: "v1",
};

function show(fact: AnalyticsFact) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><AnalyticsPanel fact={fact} /></QueryClientProvider>);
}

beforeEach(() => vi.mocked(read).mockResolvedValue(page([production]) as never));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
});

it("fermé par défaut : aucune requête tant que l'utilisateur n'ouvre pas l'analyse", () => {
  show("production");
  expect(screen.getByRole("heading", { name: ANALYTICS_FACTS.production.title })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Afficher l'analyse jour par jour" }).getAttribute("aria-expanded")).toBe("false");
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});

it("ouvert : lit le fait sur le site choisi et la période, affiche lignes, unités, fraîcheur et limites", async () => {
  show("production");
  fireEvent.click(screen.getByRole("button", { name: "Afficher l'analyse jour par jour" }));
  const table = await screen.findByRole("table");
  const call = vi.mocked(read).mock.calls[0] as unknown as [string, { query: Record<string, unknown> }];
  expect(call[0]).toBe("/analytics/production");
  expect(call[1].query).toMatchObject({ site_id: "s1", page: 1, page_size: 50 });
  expect(String(call[1].query.from) <= String(call[1].query.to)).toBe(true);
  const row = within(table).getByText("BAUXITE").closest("tr")!;
  expect(within(row).getByText("361,25")).toBeTruthy(); // kg → t, sans arrondi silencieux
  expect(within(row).getByText("12")).toBeTruthy();
  expect(screen.getByText(/Grain : site × jour local × matière/)).toBeTruthy();
  expect(screen.getByText("Pesées corrigées comptées une seule fois (limite fictive)")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Exporter (CSV)" })).toBeTruthy();
});

it("export : télécharge le CSV du même fait, même période et même site", async () => {
  vi.mocked(binaryRequest).mockResolvedValue(new Response("day;site_code\n") as never);
  const createObjectURL = vi.fn(() => "blob:fictif");
  Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
  show("fuel");
  fireEvent.click(screen.getByRole("button", { name: "Afficher l'analyse jour par jour" }));
  await screen.findByRole("table");
  fireEvent.click(screen.getByRole("button", { name: "Exporter (CSV)" }));
  await vi.waitFor(() => expect(vi.mocked(binaryRequest)).toHaveBeenCalledTimes(1));
  const url = String(vi.mocked(binaryRequest).mock.calls[0]?.[0]);
  expect(url).toMatch(/^\/analytics\/fuel\/export\?from=\d{4}-\d{2}-\d{2}&to=\d{4}-\d{2}-\d{2}&site_id=s1$/);
});

it("rôle sans la permission de lecture de l'écran : rien n'est affiché ni demandé", () => {
  grants = [{ role_code: "HR", scope_type: "TENANT", site_id: null }];
  show("fuel");
  expect(screen.queryByRole("heading")).toBeNull();
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});

it("compte de site : panneau visible pour son site, export autorisé", async () => {
  grants = [{ role_code: "FUEL_MANAGER", scope_type: "SITE", site_id: "s1" }];
  show("fuel");
  fireEvent.click(screen.getByRole("button", { name: "Afficher l'analyse jour par jour" }));
  await screen.findByRole("table");
  expect(screen.getByRole("button", { name: "Exporter (CSV)" })).toBeTruthy();
});

it("donnée absente : « — », jamais zéro ; durées et monnaie converties", () => {
  const col = (key: string, format: "money" | "hours" | "minutes" | "tonnes") => ({ key, label: key, format });
  expect(formatCell({ parts_cost_known: null }, col("parts_cost_known", "money"), "UTC")).toBe("—");
  expect(formatCell({ parts_cost_known: "1250.5", parts_currency: "GNF" }, col("parts_cost_known", "money"), "UTC")).toBe("1\u202f250,5 GNF");
  expect(formatCell({ service_seconds: "5400" }, col("service_seconds", "hours"), "UTC")).toBe("1,5");
  expect(formatCell({ cycle_seconds: "90" }, col("cycle_seconds", "minutes"), "UTC")).toBe("1,5");
  expect(formatCell({ measured_net_kg: 0 }, col("measured_net_kg", "tonnes"), "UTC")).toBe("0,0");
});

it("période invalide : pas de requête, message clair", async () => {
  show("production");
  fireEvent.click(screen.getByRole("button", { name: "Afficher l'analyse jour par jour" }));
  await screen.findByRole("table");
  vi.mocked(read).mockClear();
  const [from] = screen.getAllByDisplayValue(/\d{4}-\d{2}-\d{2}/);
  fireEvent.change(from!, { target: { value: "2099-01-01" } });
  expect(screen.getByRole("alert").textContent).toMatch(/Période invalide/);
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});
