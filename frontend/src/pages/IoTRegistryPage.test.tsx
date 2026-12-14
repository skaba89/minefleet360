import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, get, read } from "../api/client";
import { IoTRegistryPage } from "./IoTRegistryPage";

let role = "OPS_MANAGER";
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({ workspace_code: "test", user_account_id: "user-moi", timezone: "Africa/Conakry", grants: [{ role_code: role, scope_type: "SITE", site_id: "s1" }] }),
}));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ siteId: null, sites: [{ site_id: "s1", code: "MINE" }], timezoneOf: () => "Africa/Conakry" }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), get: vi.fn(), read: vi.fn(), call: vi.fn() }));

const sensor = { sensor_id: "c1", site_id: "s1", external_id: "CAPTEUR-1", sensor_kind: "TPMS", source_kind: "PHYSICAL", status: "REGISTERED" };
const state = {
  measurement_id: "m1", site_id: "s1", sensor_id: "c1", source_kind: "PHYSICAL", review_code: "LOW_PRESSURE",
  measured_at: "2026-12-10T12:00:00Z", evaluated_at: "2026-12-10T12:00:00Z", status: "REASSIGNED", version: 512,
  last_decision_at: "2026-12-10T13:00:00Z", assignment_decision_id: "d512", assignee_user_id: "user-parti",
  acknowledged: false, resolution_code: null, assignee_display_name: "Ancien Fictif", assignee_eligible: false,
};
const people = [
  { user_account_id: "aaaaaaaa-1", display_name: "Awa Fictive" },
  { user_account_id: "bbbbbbbb-2", display_name: "Awa Fictive" },
  { user_account_id: "user-moi", display_name: "Moussa Fictif" },
];
let states: { items: (typeof state)[]; truncated: boolean; older_unresolved: boolean };
let directory: () => unknown;

beforeEach(() => {
  role = "OPS_MANAGER";
  states = { items: [state], truncated: false, older_unresolved: false };
  directory = () => ({ items: people, truncated: false });
  vi.mocked(get).mockImplementation((async (path: string) => (path === "/iot/sensors" ? { items: [sensor], total: 1 } : { items: [], total: 0 })) as never);
  vi.mocked(read).mockImplementation((async (path: string) => {
    if (path.endsWith("/review-states")) return states;
    if (path.endsWith("/review-assignees")) return directory();
    if (path === "/iot/wheel-bindings" || path === "/vehicles") return { items: [], total: 0 };
    return [];
  }) as never);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

async function open() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><IoTRegistryPage /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Voir l’historique" }));
  await screen.findByText("Pression basse");
}
const readCalls = (suffix: string) => vi.mocked(read).mock.calls.filter(([path]) => path.endsWith(suffix));

it("réaffecte à une autre personne de l'annuaire quand l'affectataire n'est plus habilité", async () => {
  vi.mocked(call).mockResolvedValue({} as never);
  await open();
  expect(screen.getByRole("note").textContent).toContain("plus habilité sur ce site");
  const form = within(await screen.findByRole("form", { name: /réaffecter/i }));
  const select = await form.findByLabelText("Affectataire");
  // Homonymes distingués, utilisateur courant repéré, rien de présélectionné.
  expect([...select.querySelectorAll("option")].map((option) => option.textContent)).toEqual([
    "Choisir…", "Awa Fictive — aaaaaaaa", "Awa Fictive — bbbbbbbb", "Moussa Fictif (moi)",
  ]);
  fireEvent.change(form.getByLabelText("Motif de la réaffectation"), { target: { value: "Départ du site" } });
  const submit = form.getByRole("button", { name: "Réaffecter" }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  fireEvent.change(select, { target: { value: "bbbbbbbb-2" } });
  await waitFor(() => expect(submit.disabled).toBe(false));
  fireEvent.click(submit);
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/iot/review-decisions", {
    body: {
      measurement_id: "m1", review_code: "LOW_PRESSURE", action: "REASSIGNED", note: "Départ du site",
      assignee_user_id: "bbbbbbbb-2", assignment_decision_id: "d512", resolution_code: null,
    },
  }));
  await waitFor(() => expect(readCalls("/review-states").length).toBe(2));
});

it("recharge l'état et l'annuaire après un conflit de version", async () => {
  vi.mocked(call).mockRejectedValue(new ApiError(409, { code: "VERSION_CONFLICT", message_fr: "Modifié entre-temps.", details: null, request_id: null }));
  await open();
  const form = within(await screen.findByRole("form", { name: /réaffecter/i }));
  fireEvent.change(await form.findByLabelText("Affectataire"), { target: { value: "aaaaaaaa-1" } });
  fireEvent.change(form.getByLabelText("Motif de la réaffectation"), { target: { value: "Relève" } });
  fireEvent.click(form.getByRole("button", { name: "Réaffecter" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Modifié entre-temps.");
  await waitFor(() => expect(readCalls("/review-states").length).toBe(2));
  await waitFor(() => expect(readCalls("/review-assignees").length).toBe(2));
});

it("reste utilisable pour soi-même si l'annuaire est indisponible", async () => {
  directory = () => { throw new Error("indisponible"); };
  await open();
  expect(await screen.findByText(/Annuaire des affectataires indisponible/)).toBeTruthy();
  expect(screen.getByRole("button", { name: "Me réaffecter" })).toBeTruthy();
  expect(screen.queryByLabelText("Affectataire")).toBeNull();
});

it("annonce les observations non affichées et permet d'en charger davantage", async () => {
  states = { items: [state], truncated: true, older_unresolved: false };
  await open();
  expect(screen.getByText(/Seules les 100 observations les plus récentes/)).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Afficher plus d’observations" }));
  await waitFor(() => expect(readCalls("/review-states").at(-1)?.[1]).toMatchObject({ query: { limit: 500 } }));
});

it("ne demande pas l'annuaire pour un simple lecteur", async () => {
  role = "MECHANIC";
  await open();
  expect(readCalls("/review-assignees")).toEqual([]);
  expect(screen.queryByRole("form")).toBeNull();
});

it("n'ouvre les identifiants machine qu'aux rôles qui les administrent", async () => {
  const gateway = { gateway_id: "g1", site_id: "s1", external_id: "GW-1", model: "FICTIF", source_kind: "PHYSICAL", status: "REGISTERED" };
  vi.mocked(get).mockImplementation((async (path: string) => (path === "/iot/gateways" ? { items: [gateway], total: 1 } : { items: [], total: 0 })) as never);
  const show = () => render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}><IoTRegistryPage /></QueryClientProvider>);
  role = "WORKSHOP_CHIEF";
  show();
  expect(await screen.findByText("GW-1")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Identifiants" })).toBeNull();
  cleanup();
  role = "OPS_MANAGER";
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Identifiants" }));
  expect(screen.getByRole("heading", { name: "Identifiants machine : GW-1" })).toBeTruthy();
  await waitFor(() => expect(readCalls("/credentials")).toHaveLength(1));
});

it("signale les anomalies ouvertes plus anciennes que la période et les affiche à la demande", async () => {
  states = { items: [state], truncated: false, older_unresolved: true };
  await open();
  expect(screen.getByText(/plus anciennes que la période choisie/)).toBeTruthy();
  expect(readCalls("/review-states").at(-1)?.[1]).toMatchObject({ query: { unresolved_only: false } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher toutes les observations non clôturées" }));
  await waitFor(() => expect(readCalls("/review-states").at(-1)?.[1]).toMatchObject({ query: { unresolved_only: true } }));
  expect(await screen.findByText(/quelle que soit leur date/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText(/Période historique/), { target: { value: "168" } });
  await waitFor(() => expect(readCalls("/review-states").at(-1)?.[1]).toMatchObject({ query: { unresolved_only: false } }));
});
