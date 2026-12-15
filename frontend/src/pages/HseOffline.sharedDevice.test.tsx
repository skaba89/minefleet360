/** Tablette partagée : ce que montrent « Mes saisies » et le mode hors ligne (décision n° 12). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import {
  claimQuarantined,
  countHeldForOtherAccounts,
  eraseQuarantined,
  listForAccount,
  listQuarantine,
  type OutboxEntry,
  type QuarantineSummary,
} from "../lib/offline-outbox";
import { MyEntriesPage, OfflineFieldPage } from "./HseOffline";

const me = {
  workspace_code: "espace-fictif",
  user_account_id: "user-1",
  display_name: "Agent fictif",
  timezone: "Africa/Conakry",
  grants: [],
};
const fieldProfile = { ...me, sites: [{ site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: "Africa/Conakry" }] };
vi.mock("../auth/AuthContext", () => ({
  useMe: () => me,
  useAuth: () => ({ fieldProfile, retrySession: vi.fn() }),
}));
vi.mock("../lib/hseOfflineSync", async (original) => ({
  ...(await original<typeof import("../lib/hseOfflineSync")>()),
  syncAccount: vi.fn(async () => ({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 })),
}));
vi.mock("../lib/offline-outbox", async (original) => ({
  ...(await original<typeof import("../lib/offline-outbox")>()),
  listForAccount: vi.fn(),
  countHeldForOtherAccounts: vi.fn(),
  listQuarantine: vi.fn(),
  claimQuarantined: vi.fn(),
  eraseQuarantined: vi.fn(),
}));

const account = { tenantId: "espace-fictif", userId: "user-1" };
const quarantined = (id: string, extra: Partial<QuarantineSummary>): QuarantineSummary => ({
  operationId: id,
  quarantinedAt: "2026-12-15T06:00:00Z",
  reason: "owner_incomplete",
  createdAt: "2026-12-10T07:00:00Z",
  endpoint: "/hse/incidents",
  mine: false,
  claimable: false,
  erasable: false,
  ...extra,
});

function show(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

beforeEach(() => {
  vi.mocked(listForAccount).mockResolvedValue([]);
  vi.mocked(countHeldForOtherAccounts).mockResolvedValue(0);
  vi.mocked(listQuarantine).mockResolvedValue([]);
  vi.mocked(claimQuarantined).mockResolvedValue(undefined);
  vi.mocked(eraseQuarantined).mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("indique le nombre de saisies d'autres comptes, sans rien en montrer", async () => {
  vi.mocked(countHeldForOtherAccounts).mockResolvedValue(3);
  const client = show(<MyEntriesPage />);
  const note = await screen.findByRole("note");
  expect(note.textContent).toContain("3 saisie(s) d'autres comptes attendent leur auteur");
  expect(note.textContent).toContain("votre déconnexion ne les efface pas");
  expect(countHeldForOtherAccounts).toHaveBeenCalledWith(account);
  client.clear();
});

it("quarantaine : reprise par l'auteur reconnu, effacement seulement après confirmation, jamais de contenu", async () => {
  vi.mocked(listQuarantine).mockResolvedValue([
    quarantined("q-mine", { mine: true, claimable: true, erasable: true }),
    quarantined("q-orphan", { reason: "owner_unknown", endpoint: null, erasable: true }),
    quarantined("q-other", {}),
  ]);
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const client = show(<MyEntriesPage />);
  const section = await screen.findByRole("region", { name: "Anciennes saisies sans auteur certain" });
  expect(section.textContent).toContain("Incident HSE — saisie le 10/12/2026 07:00 — société non indiquée — indiquée comme la vôtre");
  expect(section.textContent).toContain("Saisie — saisie le 10/12/2026 07:00 — auteur non indiqué");
  expect(section.textContent).toContain("réservée à son auteur");
  expect(screen.getAllByRole("button", { name: "Reprendre dans mes saisies" })).toHaveLength(1);
  const erase = screen.getAllByRole("button", { name: "Effacer de l'appareil" });
  expect(erase).toHaveLength(2);

  fireEvent.click(erase[1]!);
  expect(confirm).toHaveBeenCalledOnce();
  expect(eraseQuarantined).not.toHaveBeenCalled();
  confirm.mockReturnValue(true);
  fireEvent.click(erase[1]!);
  await waitFor(() => expect(eraseQuarantined).toHaveBeenCalledExactlyOnceWith(account, "q-orphan"));

  fireEvent.click(screen.getByRole("button", { name: "Reprendre dans mes saisies" }));
  await waitFor(() => expect(claimQuarantined).toHaveBeenCalledExactlyOnceWith(account, "q-mine"));
  client.clear();
});

it("mode hors ligne non authentifié : nature, date et état seulement, jamais le contenu saisi", async () => {
  Object.defineProperty(navigator, "onLine", { configurable: true, value: false });
  const entry: OutboxEntry = {
    operationId: "op-1", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
    payload: { title: "Chute de pierre près du concasseur", description: "Détail confidentiel", category: "NEAR_MISS" },
    createdAt: "2026-12-15T07:00:00Z", status: "rejected", attempts: 1, errorCode: "PERMISSION_DENIED", errorMessage: "Droit retiré",
  };
  vi.mocked(listForAccount).mockResolvedValue([entry]);
  const client = show(<OfflineFieldPage />);
  const queue = await screen.findByRole("region", { name: "Déclarations saisies sur cet appareil" });
  expect(queue.textContent).toContain("Incident HSE — Presque-accident — saisi le 15/12/2026 07:00");
  expect(queue.textContent).toContain("s'affiche après la reconnexion de leur auteur");
  expect(queue.textContent).not.toContain("Chute de pierre");
  expect(queue.textContent).not.toContain("Détail confidentiel");
  expect(queue.textContent).not.toContain("Droit retiré");
  expect(screen.queryByText("Contenu saisi")).toBeNull();
  expect(screen.queryByRole("button", { name: "Retirer de la liste" })).toBeNull();
  client.clear();
});

it("« Mes saisies » (session ouverte) garde le contenu lisible pour son auteur", async () => {
  vi.mocked(listForAccount).mockResolvedValue([
    {
      operationId: "op-2", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
      payload: { title: "Fuite d'huile", description: "Flaque sous la pelle", category: "SPILL" },
      createdAt: "2026-12-15T07:00:00Z", status: "pending", attempts: 0,
    },
  ]);
  const client = show(<MyEntriesPage />);
  expect((await screen.findAllByText(/Fuite d.huile/)).length).toBeGreaterThan(0);
  expect(screen.getByText("Contenu saisi")).toBeTruthy();
  client.clear();
});
