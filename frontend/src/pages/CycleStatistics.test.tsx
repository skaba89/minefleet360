import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read } from "../api/client";
import { CycleStatistics } from "./CycleStatistics";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ sites: [{ site_id: "s1", code: "KAM" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
}));

const route = {
  site_id: "s1", origin_location_id: "o1", destination_location_id: "d1", origin_name: "Fosse", destination_name: "Verse",
  rotations: 42, median_seconds: 1800, lower_quartile_seconds: 1500, upper_quartile_seconds: 2100, unusual_rotations: 1,
};
const unusual = {
  mission_id: "m1", sequence: 3, site_id: "s1", origin_name: "Fosse", destination_name: "Verse",
  unloaded_at: "2026-12-01T10:00:00Z", duration_seconds: 14_400, median_seconds: 1800,
  loading_seconds: 600, haul_seconds: null, unloading_seconds: 300,
};
const answer = (extra: object) =>
  vi.mocked(read).mockResolvedValue({
    minimum_rotations: 10, routes: [route], unusual: [unusual], unusual_total: 1, excluded_short: 0, ...extra,
  } as never);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter><CycleStatistics siteId="s1" start="2026-12-01T00:00:00Z" end="2026-12-08T00:00:00Z" /></MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  vi.mocked(read).mockReset();
});
afterEach(cleanup);

it("affiche la durée habituelle, la dispersion et la rotation à examiner", async () => {
  answer({});
  show();
  expect(await screen.findByText("de 25 min à 35 min")).toBeTruthy();
  expect(read).toHaveBeenCalledWith("/dispatch-indicators/cycles", {
    query: { site_id: "s1", period_start: "2026-12-01T00:00:00Z", period_end: "2026-12-08T00:00:00Z" },
  });
  expect(screen.getByText("4 h 00")).toBeTruthy();
  expect(screen.getByText("—")).toBeTruthy(); // étape non saisie, jamais zéro
  expect(screen.getByRole("link", { name: "Rotation 3" }).getAttribute("href")).toBe("/missions/m1");
  expect(screen.queryByText(/plus éloignées/)).toBeNull();
});

it("ne donne aucune durée sous le minimum et annonce les rotations écartées", async () => {
  answer({
    routes: [{ ...route, rotations: 4, median_seconds: null, lower_quartile_seconds: null, upper_quartile_seconds: null, unusual_rotations: null }],
    unusual: [], unusual_total: 0, excluded_short: 2,
  });
  show();
  expect(await screen.findByText(/Pas assez de rotations pour conclure \(10 au moins\)/)).toBeTruthy();
  expect(screen.getByText(/2 rotation\(s\) trop courte\(s\)/)).toBeTruthy();
  expect(screen.queryByText("Rotations inhabituelles à examiner")).toBeNull();
});

it("annonce une liste limitée et ne propose pas de lien sans accès aux missions", async () => {
  grants = [];
  answer({ unusual_total: 37 });
  show();
  expect(await screen.findByText(/sur 37/)).toBeTruthy();
  expect(screen.getByText("Rotation 3")).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});

it("montre l'échec au lieu d'un tableau vide", async () => {
  vi.mocked(read).mockRejectedValue(new Error("indisponible"));
  show();
  expect(await screen.findByRole("alert")).toBeTruthy();
  expect(screen.queryByText(/Aucune durée/)).toBeNull();
});
