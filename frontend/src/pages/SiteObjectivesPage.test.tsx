import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read, type Schemas } from "../api/client";
import { describe as describeVersion, SiteObjectivesPage } from "./SiteObjectivesPage";

let grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null as string | null }];
let siteId: string | null = "s1";
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId, sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

const version = (extra: Partial<Schemas["ObjectiveVersion"]>): Schemas["ObjectiveVersion"] => ({
  site_objective_id: "o1", site_id: "s1", indicator: "TECHNICAL_AVAILABILITY", version: 1, action: "DEFINE", target_value: "92.500",
  unit: "%", direction: "INCREASE", period_days: null, valid_from: "2026-11-01T08:00:00Z", valid_until: null, reason: "Cible fictive",
  created_by: "u1", created_by_name: "Nom-Test", created_at: "2026-11-01T08:00:00Z", ...extra,
});
const indicator = (extra: Partial<Schemas["IndicatorObjectives"]>): Schemas["IndicatorObjectives"] => ({
  indicator: "MTTR", label: "Délai de remise en service", unit: "h", period_bound: false, can_manage: true, latest_version: 0,
  current: null, history: [], ...extra,
});
const reply = {
  site_id: "s1",
  generated_at: "2026-12-15T00:00:00Z",
  indicators: [
    indicator({
      indicator: "TECHNICAL_AVAILABILITY", label: "Disponibilité technique", unit: "%", latest_version: 2, current: version({}),
      history: [version({ site_objective_id: "o2", version: 2, target_value: "95.000", valid_from: "2027-01-01T00:00:00Z", reason: "Relèvement fictif" }), version({})],
    }),
    indicator({}),
    indicator({ indicator: "OPERATING_COST", label: "Coût d'exploitation", unit: null, period_bound: true }),
  ],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><SiteObjectivesPage /></QueryClientProvider>);
  return client;
}

beforeEach(() => {
  vi.mocked(read).mockResolvedValue(reply as never);
  vi.mocked(call).mockResolvedValue({ data: {}, etag: null } as never);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  siteId = "s1";
});

it("affiche l'objectif en vigueur, « objectif non défini » sinon, et l'historique complet", async () => {
  const client = show();
  const row = (name: string) => screen.getByRole("rowheader", { name }).closest("tr")!;
  await screen.findByRole("table");
  expect(within(row("Disponibilité technique")).getByText(/^92,5 % \(hausse souhaitée\)/)).toBeTruthy();
  const history = within(row("Disponibilité technique")).getByRole("list", { name: "Historique : Disponibilité technique" });
  expect(within(history).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
    expect.stringMatching(/^Version 2 : 95 % \(hausse souhaitée\), à partir du .*par Nom-Test\. Motif : Relèvement fictif$/),
    expect.stringMatching(/^Version 1 : 92,5 % .*Motif : Cible fictive$/),
  ]);
  expect(within(row("Délai de remise en service")).getByText("Objectif non défini")).toBeTruthy();
  expect(within(row("Coût d'exploitation")).getByText("Aucune saisie")).toBeTruthy();
  expect(vi.mocked(read).mock.calls[0]).toEqual(["/sites/{site_id}/objectives", { path: { site_id: "s1" } }]);
  client.clear();
});

it("saisit une version avec la dernière version connue, l'unité de l'indicateur et la date d'effet à l'heure du site", async () => {
  const client = show();
  fireEvent.click(await screen.findByRole("button", { name: "Saisir un objectif : Disponibilité technique" }));
  const form = screen.getByRole("form", { name: "Objectif : Disponibilité technique" });
  fireEvent.change(within(form).getByLabelText("Valeur cible"), { target: { value: "96" } });
  fireEvent.change(within(form).getByLabelText("Sens souhaité"), { target: { value: "INCREASE" } });
  fireEvent.change(within(form).getByLabelText(/Date d'effet/), { target: { value: "2027-02-01T07:00" } });
  fireEvent.change(within(form).getByLabelText("Motif"), { target: { value: "Cible fictive 2027" } });
  fireEvent.click(within(form).getByRole("button", { name: "Enregistrer la version" }));
  await waitFor(() => expect(call).toHaveBeenCalledOnce());
  expect(vi.mocked(call).mock.calls[0]).toEqual([
    "post",
    "/sites/{site_id}/objectives",
    {
      path: { site_id: "s1" },
      body: {
        indicator: "TECHNICAL_AVAILABILITY", action: "DEFINE", expected_version: 2, reason: "Cible fictive 2027",
        // Conakry : UTC+0.
        valid_from: "2027-02-01T07:00:00.000Z", target_value: "96", unit: "%", direction: "INCREASE", period_days: undefined, valid_until: undefined,
      },
    },
  ]);
  client.clear();
});

it("coût : devise ISO en majuscules et durée de référence ; un conflit de version est affiché", async () => {
  vi.mocked(call).mockRejectedValue(new ApiError(409, { code: "VERSION_CONFLICT", message_fr: "La ressource a été modifiée entre-temps. Rechargez puis réessayez.", details: { latest_version: 1 }, request_id: null }));
  const client = show();
  fireEvent.click(await screen.findByRole("button", { name: "Saisir un objectif : Coût d'exploitation" }));
  const form = screen.getByRole("form", { name: "Objectif : Coût d'exploitation" });
  expect(within(form).queryByRole("option", { name: "Retirer l'objectif" })).toBeNull(); // rien à retirer
  fireEvent.change(within(form).getByLabelText("Valeur cible"), { target: { value: "1500000" } });
  fireEvent.change(within(form).getByLabelText("Devise (ISO)"), { target: { value: "gnf" } });
  fireEvent.change(within(form).getByLabelText("Sens souhaité"), { target: { value: "DECREASE" } });
  fireEvent.change(within(form).getByLabelText("Durée de référence"), { target: { value: "7" } });
  fireEvent.change(within(form).getByLabelText("Motif"), { target: { value: "Budget fictif" } });
  fireEvent.click(within(form).getByRole("button", { name: "Enregistrer la version" }));
  await screen.findByText(/modifiée entre-temps/);
  const body = (vi.mocked(call).mock.calls[0]![2] as { body: Record<string, unknown> }).body;
  expect([body.unit, body.period_days, body.expected_version, body.valid_from]).toEqual(["GNF", 7, 0, undefined]);
  client.clear();
});

it("lecture seule sans droit de saisie ; aucun site choisi ; aucun droit", async () => {
  grants = [{ role_code: "AUDITOR", scope_type: "TENANT", site_id: null }];
  vi.mocked(read).mockResolvedValue({ ...reply, indicators: reply.indicators.map((i) => ({ ...i, can_manage: false })) } as never);
  let client = show();
  await screen.findByRole("table");
  expect(screen.queryByRole("button", { name: /Saisir un objectif/ })).toBeNull();
  client.clear();
  cleanup();
  siteId = null;
  vi.mocked(read).mockClear();
  client = show();
  expect(screen.getByText(/Choisissez un site/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  client.clear();
  cleanup();
  grants = [{ role_code: "DRIVER", scope_type: "SITE", site_id: "s1" }];
  client = show();
  expect(screen.getByRole("alert").textContent).toContain("Vous n'avez pas accès");
  expect(read).not.toHaveBeenCalled();
  client.clear();
});

it("décrit un retrait sans valeur", () => {
  expect(describeVersion(version({ action: "WITHDRAW", target_value: null, unit: null, direction: null }))).toBe("Objectif retiré");
  expect(describeVersion(version({ indicator: "FUEL_DISTRIBUTED", unit: "L", target_value: "20000.000", period_days: 30, direction: "DECREASE" })))
    .toBe("20 000 L sur 30 jours (baisse souhaitée)");
});
