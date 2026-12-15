import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { read } from "../api/client";
import { CostsPage } from "./CostsPage";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [
  { role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null },
];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ siteId: null, sites: [{ site_id: "s1", code: "MINE", name: "Mine" }] }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

const zero = { amount: "0", status: "COMPLETE", currency: null, missing: [] };
const report = {
  period_start: "2026-10-03T00:00:00Z",
  period_end: "2026-11-02T00:00:00Z",
  vehicles: [
    {
      vehicle_id: "v1", fleet_number: "CAM-COUTEUX", site_id: "s1",
      fuel: { amount: "1200000.00", status: "ESTIMATED", currency: "GNF", missing: [] },
      parts: { amount: "300000.00", status: "COMPLETE", currency: "GNF", missing: [] },
      labour: { amount: "100000.00", status: "COMPLETE", currency: "GNF", missing: [] },
      tyres: zero, total: "1600000.00", total_status: "ESTIMATED", currency: "GNF", missing: [],
      km: "500.0", hours: "0", tonnes: "0.000", missions: 0, cost_per_km: "3200.00", cost_per_hour: null,
      cost_per_tonne: null, cost_per_mission: null,
    },
    {
      vehicle_id: "v2", fleet_number: "PELLE-SANS-TAUX", site_id: "s1", fuel: zero, parts: zero,
      labour: { amount: null, status: "INSUFFICIENT", currency: null, missing: ["taux horaire de main-d'œuvre"] },
      tyres: zero, total: null, total_status: "INSUFFICIENT", currency: null, missing: ["taux horaire de main-d'œuvre"],
      km: "0", hours: "0", tonnes: "0.000", missions: 0, cost_per_km: null, cost_per_hour: null, cost_per_tonne: null,
      cost_per_mission: null,
    },
  ],
  sites: [{ site_id: "s1", total: "1600000.00", total_status: "PARTIAL", vehicles: 2 }],
};

beforeEach(() => {
  vi.mocked(read).mockImplementation((async (path: string) => (path.startsWith("/contract-tariffs") ? [] : path === "/finance/revenue" ? { contracts: [], sites: [] } : report)) as never);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><CostsPage /></MemoryRouter></QueryClientProvider>);
  return client;
}

it("ne présente pas l'absence de dépense comme un coût nul, et garde les centimes des coûts unitaires", async () => {
  const [first] = report.vehicles;
  const changed = {
    ...report,
    vehicles: [
      { ...first!, currency: "EUR", cost_per_km: "1.37" },
      { ...first!, vehicle_id: "v3", fleet_number: "SANS-DEPENSE", fuel: zero, parts: zero, labour: zero, total: "0.00",
        total_status: "COMPLETE", currency: null, hours: "30.0", cost_per_km: null },
    ],
    sites: [{ site_id: "s1", total: "1600000.00", total_status: "ESTIMATED", vehicles: 2, currency: "EUR" }],
  };
  vi.mocked(read).mockImplementation((async (path: string) => (path.startsWith("/contract-tariffs") ? [] : path === "/finance/revenue" ? { contracts: [], sites: [] } : changed)) as never);
  const client = show();
  const row = (await screen.findByText("SANS-DEPENSE")).closest("tr")!;
  expect(row.textContent).toContain("Aucune dépense enregistrée");
  expect(row.textContent).not.toContain("Complet");
  expect(screen.getByText(/^\/ km : 1,37\sEUR$/)).toBeTruthy();
  expect(screen.getByText(/1\s600\s000 EUR \(2 engin/)).toBeTruthy();
  client.clear();
});

it("distingue coûts estimés, complets et données insuffisantes, sans chiffre inventé", async () => {
  const client = show();
  expect(await screen.findByText("CAM-COUTEUX")).toBeTruthy();
  expect(screen.getAllByText("Estimé").length).toBeGreaterThan(0);
  expect(screen.getAllByText(/1\s600\s000 GNF/).length).toBeGreaterThan(0);
  expect(screen.getByText(/^\/ km : 3\s200\sGNF$/)).toBeTruthy();
  expect(screen.getAllByText("Données insuffisantes").length).toBeGreaterThan(0);
  expect(screen.getByText(/Manque : taux horaire de main-d'œuvre/)).toBeTruthy();
  expect(screen.queryByRole("region", { name: "Taux horaires de main-d'œuvre" })).toBeNull();
  client.clear();
});

it("la finance gère les taux horaires", async () => {
  grants = [{ role_code: "FINANCE", scope_type: "TENANT", site_id: null }];
  vi.mocked(read).mockImplementation((async (path: string) => (path === "/costs/labour-rates" || path.startsWith("/contract-tariffs") ? [] : path === "/finance/revenue" ? { contracts: [], sites: [] } : report)) as never);
  const client = show();
  expect(await screen.findByRole("region", { name: "Taux horaires de main-d'œuvre" })).toBeTruthy();
  client.clear();
});

it("présente le coût unitaire d'un total partiel comme un minimum", async () => {
  const [first] = report.vehicles;
  const partial = {
    ...report,
    vehicles: [{ ...first!, total: "1300000.00", total_status: "PARTIAL", cost_per_km: "2600.00", cost_per_mission: "650000.00", missions: 2 }],
  };
  vi.mocked(read).mockImplementation((async (path: string) => (path.startsWith("/contract-tariffs") ? [] : path === "/finance/revenue" ? { contracts: [], sites: [] } : partial)) as never);
  const client = show();
  expect(await screen.findByText(/^\/ km : 2\s600\sGNF \(minimum\)$/)).toBeTruthy();
  expect(screen.getByText(/^\/ mission : 650\s000\sGNF \(minimum\)$/)).toBeTruthy();
  expect(screen.getByText(/^\/ tonne : —$/)).toBeTruthy();
  client.clear();
});

it("n'affiche pas un tonnage nul à qui ne lit pas les indicateurs dispatch", async () => {
  grants = [{ role_code: "WORKSHOP_CHIEF", scope_type: "TENANT", site_id: null }];
  const client = show();
  const row = (await screen.findByText("CAM-COUTEUX")).closest("tr")!;
  expect(row.textContent).toContain("tonnage non autorisé");
  expect(row.textContent).not.toMatch(/0\s?t ·/);
  client.clear();
});

it("affiche le tonnage mesuré à qui lit les indicateurs dispatch", async () => {
  const client = show();
  const row = (await screen.findByText("CAM-COUTEUX")).closest("tr")!;
  expect(row.textContent).toContain("0 t ·");
  expect(row.textContent).not.toContain("tonnage non autorisé");
  client.clear();
});
