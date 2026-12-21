import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read } from "../api/client";
import { WeighingForm } from "./WeighingPages";

vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", sites: [{ site_id: "s1", code: "MINE-A" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  call: vi.fn(),
}));

// Pesée existante (valeurs fictives) : son pont-bascule n'est connu de la liste qu'une fois /site-locations chargé.
const ticket = {
  weighing_ticket_id: "t1", site_id: "s1", weighbridge_location_id: "pont-1", ticket_number: "W-FICTIF",
  source: "WEIGHBRIDGE", degraded_reason: null, weighed_at: "2026-12-21T12:45:12Z", gross_kg: 52_000, tare_kg: 18_000,
} as never;

let resolveBridges: (value: unknown) => void = () => undefined;

function show(onSubmit = vi.fn().mockResolvedValue({})) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <WeighingForm siteId="s1" title="Corriger la pesée W-FICTIF" submitLabel="Enregistrer la correction"
        initial={ticket} onCancel={() => undefined} onSubmit={onSubmit} />
    </QueryClientProvider>,
  );
  return onSubmit;
}

beforeEach(() => {
  vi.mocked(read).mockReset().mockImplementation((() => new Promise((resolve) => { resolveBridges = resolve; })) as never);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("P13-12 : envoi impossible tant que les ponts-bascules chargent, puis possible avec le pont d'origine", async () => {
  const onSubmit = show();
  const save = screen.getByRole<HTMLButtonElement>("button", { name: "Enregistrer la correction" });
  // Avant le correctif : bouton actif alors que la liste n'affiche que « — Choisir — » ; le navigateur bloquait
  // l'envoi sans message (échec intermittent de pesees-actions.spec.ts:78).
  expect(save.disabled).toBe(true);
  expect(screen.getByText("Chargement des ponts-bascules…")).toBeTruthy();

  await act(async () => {
    resolveBridges([{ site_location_id: "pont-1", name: "Pont fictif", kind: "WEIGHBRIDGE" }]);
  });
  expect(await screen.findByRole("option", { name: "Pont fictif", selected: true })).toBeTruthy();
  expect(save.disabled).toBe(false);
  expect(screen.queryByText("Chargement des ponts-bascules…")).toBeNull();
  fireEvent.click(save);
  await vi.waitFor(() => expect(onSubmit).toHaveBeenCalledTimes(1));
  expect(onSubmit.mock.calls[0]![0]).toMatchObject({ weighbridge_location_id: "pont-1", ticket_number: "W-FICTIF" });
});
