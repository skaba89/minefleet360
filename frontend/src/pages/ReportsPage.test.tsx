import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { figureValue, ReportsPage } from "./ReportsPage";

let grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null as string | null }];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

type Figure = Schemas["ReportFigure"];
const figure = (extra: Partial<Figure>): Figure => ({
  code: "FUEL_DISTRIBUTED", title: "Carburant distribué", module: "carburant", status: "OK", value: "1200.000", unit: "L", digits: 0,
  detail: "Sorties de cuve approuvées", definition: "Définition fictive", source: "GET /fuel/dashboard → distributed_liters",
  period: "PERIOD", link: "/carburant", ...extra,
});
const reply = (): Schemas["ReportOut"] => ({
  available: [{ code: "DIRECTION", title: "Direction" }, { code: "FUEL", title: "Carburant" }],
  report: "DIRECTION", title: "Direction", site_id: "s1", sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }],
  period_days: 30, period_start: "2026-11-18T10:00:00Z", period_end: "2026-12-18T10:00:00Z", generated_at: "2026-12-18T10:02:00Z",
  computed_by: "Chiffres calculés par l'application (aucune saisie, aucune IA), à partir des écrans d'origine.",
  hidden_items: 1, hidden_sections: ["Suivi des positions"], limits: ["Limite fictive du rapport"],
  sections: [
    {
      code: "FUEL", title: "Carburant", module: "carburant", sources: ["GET /fuel/dashboard (fuel.stock.read)"], limits: ["Limite de section"],
      figures: [
        figure({}),
        figure({ code: "CONTRACT_MARGIN", title: "Marge par contrat", status: "METHOD_NOT_VALIDATED", value: null, unit: null, period: "NONE" }),
        figure({ code: "MTBF", title: "Temps moyen entre pannes", status: "NO_DATA", value: null, unit: null }),
      ],
      tables: [{
        code: "FUEL_FORECAST", title: "Prévision par cuve", definition: "Moyenne évaluée.", source: "GET /fuel/dashboard?analysis=true",
        period: "INSTANT", columns: ["Cuve", "Statut"], rows: [["CUVE-1", "INSUFFICIENT_DATA"], ["CUVE-2", null]], truncated: false, limits: [],
      }],
    },
  ],
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><ReportsPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => vi.mocked(read).mockResolvedValue(reply() as never));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
});

it("affiche période, sites, date de génération, mention, sections, tableaux et limites", async () => {
  show();
  await screen.findByText("Rapport Direction");
  expect(screen.getByText(/Chiffres calculés par l'application/)).toBeTruthy();
  expect(screen.getByText("Mine fictive (MINE)")).toBeTruthy();
  expect(screen.getByText(/Suivi des positions/)).toBeTruthy();
  const row = screen.getByText("Carburant distribué").closest("tr")!;
  expect(within(row).getByText(/^1.200 L$/)).toBeTruthy();
  expect(screen.getByText("CUVE-1")).toBeTruthy();
  expect(screen.getByText("Limite fictive du rapport")).toBeTruthy();
  expect(screen.getByText(/GET \/fuel\/dashboard \(fuel.stock.read\)/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Exporter (CSV)" })).toBeTruthy();
  expect(vi.mocked(read)).toHaveBeenCalledWith("/reports", { query: { report: undefined, site_id: "s1", period_days: 30 } });
});

it("n'invente ni zéro ni chiffre sans méthode validée", () => {
  expect(figureValue(figure({ status: "NO_DATA", value: null }))).toBe("—");
  expect(figureValue(figure({ status: "METHOD_NOT_VALIDATED", value: null }))).toBe("Méthode non validée");
  expect(figureValue(figure({ status: "PARTIAL", value: "5", unit: "GNF" }))).toBe("≥ 5 GNF");
});

it("change de rapport et de période, et imprime avec le navigateur", async () => {
  const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
  show();
  await screen.findByText("Rapport Direction");
  fireEvent.change(screen.getByLabelText("Rapport"), { target: { value: "FUEL" } });
  fireEvent.change(screen.getByLabelText("Période"), { target: { value: "7" } });
  await waitFor(() =>
    expect(vi.mocked(read)).toHaveBeenLastCalledWith("/reports", { query: { report: "FUEL", site_id: "s1", period_days: 7 } }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "Imprimer / PDF" }));
  expect(print).toHaveBeenCalled();
});

it("refuse l'écran sans droit de lecture des rapports", async () => {
  grants = [{ role_code: "HR", scope_type: "TENANT", site_id: null }];
  show();
  expect(screen.queryByText("Rapports périodiques")).toBeNull();
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});
