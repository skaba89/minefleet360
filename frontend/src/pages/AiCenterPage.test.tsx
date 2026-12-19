import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { AiCenterPage } from "./AiCenterPage";

let grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null as string | null }];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

type Status = Schemas["AiStatusOut"];
const feature = (code: Schemas["AiFeature"]["code"], status: Schemas["AiFeature"]["status"], link: string | null): Schemas["AiFeature"] => ({
  code, title: `Fonction ${code}`, description: "Description fictive", status, reason: `Raison ${code}`, fallback: "Texte calculé",
  permission: "supervision.copilot.ask", route: link ? "GET /fictif" : null, link,
});
const reply = (extra: Partial<Status["gateway"]> = {}): Status => ({
  generated_at: "2026-12-19T10:00:00Z",
  gateway: {
    status: "DISABLED", reason: "Passerelle coupée (MF_AI_GATEWAY_ENABLED=false)", enabled: false, configured: false,
    breaker_open: false, breaker_open_remaining_s: 0, paused_reason: null, paused_remaining_s: 0, call_in_progress: false,
    last_outcome: null, qualified: false, ...extra,
  },
  features: [
    feature("QUALITY_SUMMARY", "DISABLED", "/qualite-donnees"),
    feature("COPILOT_EXPLANATION", "DISABLED", "/copilote"),
    feature("COPILOT_FREE_TEXT", "NOT_QUALIFIED", null),
  ],
  measures: [
    { code: "CONSECUTIVE_FAILURES", title: "Échecs consécutifs", value: 0, measured: true, source: "Coupe-circuit", scope: "Processus" },
    { code: "CALLS", title: "Nombre d'appels", value: null, measured: false, source: "Journal", scope: "—" },
  ],
  limits: ["Limite fictive du centre"],
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><AiCenterPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => vi.mocked(read).mockResolvedValue(reply() as never));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
});

it("affiche l'état réel : passerelle désactivée, fonctionnalités désactivées ou non qualifiées, rien d'actif", async () => {
  show();
  const gateway = await screen.findByRole("region", { name: /Passerelle IA/ });
  expect(within(gateway).getByText("Désactivée")).toBeTruthy();
  expect(within(gateway).getByText(/MF_AI_GATEWAY_ENABLED=false/)).toBeTruthy();
  expect(within(gateway).getByText("non consignée (docs/AI_GATEWAY.md, P11-04)")).toBeTruthy();
  expect(within(gateway).getByText("aucun depuis le démarrage")).toBeTruthy();
  expect(vi.mocked(read)).toHaveBeenCalledWith("/ai/status");
  const rows = screen.getAllByRole("row").filter((r) => r.getAttribute("data-feature"));
  expect(rows.map((r) => r.getAttribute("data-status"))).toEqual(["DISABLED", "DISABLED", "NOT_QUALIFIED"]);
  const freeText = rows[2]!;
  expect(within(freeText).getByText("Non qualifiée")).toBeTruthy();
  expect(within(freeText).queryByRole("link")).toBeNull();
  expect(within(rows[1]!).getByRole("link", { name: "Ouvrir" }).getAttribute("href")).toBe("/copilote");
  // Aucun tableau ne montre un statut « Active » (seule la légende le nomme).
  for (const row of rows) expect(within(row).queryByText("Active")).toBeNull();
});

it("n'invente aucun compteur : valeur réelle ou « non mesuré »", async () => {
  show();
  const calls = (await screen.findByText("Nombre d'appels")).closest("tr")!;
  expect(within(calls).getByText("non mesuré")).toBeTruthy();
  const failures = screen.getByText("Échecs consécutifs").closest("tr")!;
  expect(within(failures).getByText("0")).toBeTruthy();
});

it("montre le coupe-circuit ouvert et la pause quand l'état réel les signale", async () => {
  vi.mocked(read).mockResolvedValue(reply({
    status: "UNAVAILABLE", reason: "Coupe-circuit ouvert", enabled: true, configured: true, breaker_open: true,
    breaker_open_remaining_s: 42, paused_reason: "BUSY", paused_remaining_s: 7, last_outcome: "UNAVAILABLE",
  }) as never);
  show();
  const gateway = await screen.findByRole("region", { name: /Passerelle IA/ });
  expect(within(gateway).getByText("Indisponible")).toBeTruthy();
  expect(within(gateway).getByText("ouvert (encore 42 s)")).toBeTruthy();
  expect(within(gateway).getByText("saturation, encore 7 s")).toBeTruthy();
  expect(within(gateway).getByText("passerelle injoignable ou en erreur")).toBeTruthy();
});

it("refuse l'écran sans supervision.ai.read, sans appel au serveur", () => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  show();
  expect(screen.getByRole("alert").textContent).toContain("Vous n'avez pas accès à cette page.");
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});
