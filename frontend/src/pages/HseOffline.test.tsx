import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { ApiError, call, read } from "../api/client";
import { queueIncident, queueInspection, syncAccount } from "../lib/hseOfflineSync";
import { listForAccount, removeEntry, updateEntry, type OutboxEntry } from "../lib/offline-outbox";
import { MyEntriesPage, OfflineFieldPage } from "./HseOffline";
import { HsePage } from "./HsePages";

const me = {
  workspace_code: "espace-fictif",
  user_account_id: "user-1",
  display_name: "Agent fictif",
  timezone: "Africa/Conakry",
  grants: [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "site-1" }],
};
const fieldProfile = {
  workspace_code: "espace-fictif",
  user_account_id: "user-1",
  display_name: "Agent fictif",
  timezone: "Africa/Conakry",
  sites: [{ site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: "Africa/Conakry" }],
};
const retrySession = vi.fn();
vi.mock("../auth/AuthContext", () => ({
  useMe: () => me,
  useAuth: () => ({ fieldProfile, retrySession }),
}));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({
    siteId: "site-1",
    sites: [{ site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: "Africa/Conakry" }],
    timezoneOf: () => "Africa/Conakry",
  }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  call: vi.fn(),
}));
vi.mock("../lib/hseOfflineSync", async (original) => ({
  ...(await original<typeof import("../lib/hseOfflineSync")>()),
  queueIncident: vi.fn(),
  queueInspection: vi.fn(),
  syncAccount: vi.fn(),
}));
vi.mock("../lib/offline-outbox", async (original) => ({
  ...(await original<typeof import("../lib/offline-outbox")>()),
  listForAccount: vi.fn(),
  removeEntry: vi.fn(),
  updateEntry: vi.fn(),
}));

function setOnline(value: boolean) {
  Object.defineProperty(navigator, "onLine", { configurable: true, value });
}

function show(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>{node}</MemoryRouter>
    </QueryClientProvider>,
  );
  return client;
}

function fillAndSubmit(button: string) {
  fireEvent.change(screen.getByLabelText("Titre"), { target: { value: "Fuite d'huile" } });
  fireEvent.change(screen.getByLabelText("Description des faits"), { target: { value: "Flaque d'huile sous la pelle." } });
  fireEvent.click(screen.getByRole("button", { name: button }));
}

beforeEach(() => {
  vi.mocked(read).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 } as never);
  vi.mocked(listForAccount).mockResolvedValue([]);
  vi.mocked(queueIncident).mockResolvedValue({} as never);
  vi.mocked(syncAccount).mockResolvedValue({ kind: "done", synchronized: 0, rejected: 0, waiting: 0 });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  setOnline(true);
  localStorage.clear();
});

it("hors ligne, la déclaration est placée dans la file locale sans appel serveur", async () => {
  setOnline(false);
  const client = show(<HsePage />);
  fireEvent.click(screen.getByRole("button", { name: "Déclarer un incident" }));
  fillAndSubmit("Enregistrer sur l'appareil");
  await waitFor(() => expect(queueIncident).toHaveBeenCalledOnce());
  expect(call).not.toHaveBeenCalled();
  expect(vi.mocked(queueIncident).mock.calls[0]![0]).toEqual({ tenantId: "espace-fictif", userId: "user-1" });
  expect(vi.mocked(queueIncident).mock.calls[0]![1]).toMatchObject({ site_id: "site-1", title: "Fuite d'huile" });
  client.clear();
});


/** P11-02 : la saisie est enregistrée AVANT l'envoi ; la file renvoie l'entrée créée avec la clé de l'envoi. */
function queueReturnsEntry() {
  vi.mocked(queueIncident).mockImplementation(async (...args: unknown[]) => ({
    operationId: args[3] as string, tenantId: "espace-fictif", userId: "user-1", siteId: "site-1",
    endpoint: "/hse/incidents", payload: {}, createdAt: "2026-12-18T07:00:00Z",
    status: "pending", attempts: 0,
  }) as never);
}

it("une réponse perdue en ligne bascule dans la file avec la même clé d'idempotence", async () => {
  queueReturnsEntry();
  vi.mocked(call).mockRejectedValue(
    new ApiError(0, { code: "NETWORK_ERROR", message_fr: "Connexion impossible", details: null, request_id: null }),
  );
  const client = show(<HsePage />);
  fireEvent.click(screen.getByRole("button", { name: "Déclarer un incident" }));
  fillAndSubmit("Enregistrer la déclaration");
  await waitFor(() => expect(queueIncident).toHaveBeenCalledOnce());
  const key = (vi.mocked(call).mock.calls[0]![2] as { idempotencyKey: string }).idempotencyKey;
  expect(key).toMatch(/^[0-9a-f-]{36}$/);
  expect(vi.mocked(queueIncident).mock.calls[0]![3]).toBe(key);
  // Enregistrée avant l'envoi, laissée en attente après la coupure (P11-02).
  expect(vi.mocked(queueIncident).mock.invocationCallOrder[0]!).toBeLessThan(vi.mocked(call).mock.invocationCallOrder[0]!);
  expect(vi.mocked(updateEntry).mock.calls.at(-1)![0]).toMatchObject({ operationId: key, status: "pending", errorCode: "NETWORK_ERROR" });
  client.clear();
});

it("un refus serveur n'est pas mis en attente : il reste « refusé » avec son motif, jamais retiré sans l'auteur", async () => {
  queueReturnsEntry();
  vi.mocked(call).mockRejectedValue(
    new ApiError(422, { code: "REFERENCE_NOT_FOUND", message_fr: "Une ressource référencée est introuvable.", details: null, request_id: null }),
  );
  const client = show(<HsePage />);
  fireEvent.click(screen.getByRole("button", { name: "Déclarer un incident" }));
  fillAndSubmit("Enregistrer la déclaration");
  expect(await screen.findByText("Une ressource référencée est introuvable.")).toBeTruthy();
  // P11-02 : enregistrée avant l'envoi ; P12-04b : marquée refusée avec son motif et conservée (« Mes saisies »).
  const key = (vi.mocked(call).mock.calls[0]![2] as { idempotencyKey: string }).idempotencyKey;
  expect(vi.mocked(updateEntry).mock.calls.at(-1)![0]).toMatchObject({
    operationId: key, status: "rejected", errorCode: "REFERENCE_NOT_FOUND", errorMessage: "Une ressource référencée est introuvable.",
  });
  expect(removeEntry).not.toHaveBeenCalled();
  client.clear();
});

it("affiche l'accusé de réception, les rejets et synchronise au retour du réseau", async () => {
  vi.mocked(listForAccount).mockResolvedValue([
    {
      operationId: "op-1", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
      payload: { title: "Chute de pierres", category: "UNSAFE_CONDITION" }, createdAt: "2026-11-02T08:00:00Z",
      status: "synchronized", attempts: 1, serverId: "inc-9", serverReference: "HSE-000042",
    },
    {
      operationId: "op-2", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
      payload: { title: "Site retiré", category: "OTHER" }, createdAt: "2026-11-02T08:05:00Z",
      status: "rejected", attempts: 1, errorCode: "PERMISSION_DENIED",
    },
    {
      operationId: "op-3", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
      payload: { title: "En attente", category: "SPILL" }, createdAt: "2026-11-02T08:10:00Z",
      status: "pending", attempts: 0,
    },
  ]);
  const client = show(<HsePage />);
  expect(await screen.findByText("Synchronisé — HSE-000042")).toBeTruthy();
  expect(screen.getByText(/plus le droit d'enregistrer cette saisie/)).toBeTruthy();
  expect(screen.getByText("En attente de synchronisation")).toBeTruthy();
  await waitFor(() => expect(syncAccount).toHaveBeenCalledWith({ tenantId: "espace-fictif", userId: "user-1" }));
  client.clear();
});

it("mode hors ligne au démarrage : déclaration seule, sans synchronisation ni appel API", async () => {
  setOnline(false);
  const client = show(<OfflineFieldPage />);
  expect(screen.getByText(/mode hors ligne/)).toBeTruthy();
  fillAndSubmit("Enregistrer sur l'appareil");
  await waitFor(() => expect(queueIncident).toHaveBeenCalledOnce());
  expect(await screen.findByText(/en attente de synchronisation/)).toBeTruthy();
  expect(syncAccount).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Réessayer la connexion" }));
  expect(retrySession).toHaveBeenCalledOnce();
  client.clear();
});

it("après une tentative en échec, la resynchronisation repart à 5 s plutôt qu'à la cadence de 30 s", async () => {
  const pendingEntry = {
    operationId: "op-1", tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents",
    payload: { title: "En attente", category: "SPILL" }, createdAt: "2026-11-02T08:10:00Z",
    status: "pending" as const, attempts: 1, errorCode: "NETWORK_ERROR",
  };
  vi.useFakeTimers();
  try {
    vi.mocked(listForAccount).mockResolvedValue([pendingEntry]);
    // syncAccount laisse l'opération en attente : échec transitoire (réponse perdue).
    vi.mocked(syncAccount).mockResolvedValue({ kind: "done", synchronized: 0, rejected: 0, waiting: 1 });
    const client = show(<HsePage />);
    await vi.advanceTimersByTimeAsync(0);
    expect(syncAccount).toHaveBeenCalledTimes(1); // synchronisation immédiate à l'entrée en attente
    await vi.advanceTimersByTimeAsync(5_000);
    expect(syncAccount).toHaveBeenCalledTimes(2); // rejeu rapide après l'échec, pas d'attente de 30 s
    await vi.advanceTimersByTimeAsync(20_000);
    expect(syncAccount).toHaveBeenCalledTimes(6); // rejeu maintenu toutes les 5 s tant que l'envoi échoue
    await vi.advanceTimersByTimeAsync(5_000);
    expect(syncAccount).toHaveBeenCalledTimes(7);
    client.clear();
  } finally {
    vi.useRealTimers();
  }
});

/** Kit préparé en ligne pour le compte fictif (tranche 3) : deux sites, un engin sur chacun. */
function storeKit() {
  localStorage.setItem(
    "minefleet-field-inspection-kit-v1",
    JSON.stringify({
      workspace_code: "espace-fictif",
      user_account_id: "user-1",
      saved_at: new Date(Date.now() - 3600 * 1000).toISOString(),
      sites: [
        { site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: "Africa/Conakry" },
        { site_id: "site-2", code: "PORT", name: "Port fictif", timezone: "Africa/Conakry" },
      ],
      templates: [
        {
          hse_checklist_template_id: "tpl-veh",
          code: "VEH",
          name: "Contrôle engin",
          version: 3,
          target_type: "VEHICLE",
          items: [
            { key: "freins", label: "Freins efficaces", critical: true },
            { key: "feux", label: "Feux", critical: false },
          ],
        },
      ],
      vehicles: [
        { vehicle_id: "veh-1", site_id: "site-1", fleet_number: "CAM-01" },
        { vehicle_id: "veh-2", site_id: "site-2", fleet_number: "CAM-99" },
      ],
    }),
  );
}

it("mode hors ligne au démarrage : sans kit préparé, l'inspection n'est pas proposée", () => {
  setOnline(false);
  const client = show(<OfflineFieldPage />);
  expect(screen.queryByRole("button", { name: "Réaliser une inspection" })).toBeNull();
  client.clear();
});

it("mode hors ligne au démarrage : inspection depuis le kit, mise en file sans aucun appel API", async () => {
  setOnline(false);
  storeKit();
  const client = show(<OfflineFieldPage />);
  fireEvent.click(screen.getByRole("button", { name: "Réaliser une inspection" }));
  fireEvent.change(screen.getByLabelText("Checklist"), { target: { value: "tpl-veh" } });
  // Seuls les engins du site choisi sont proposés.
  const engin = screen.getByLabelText("Engin");
  expect(Array.from(engin.querySelectorAll("option")).map((o) => o.textContent)).toEqual(["— Choisir —", "CAM-01"]);
  fireEvent.change(engin, { target: { value: "veh-1" } });
  fireEvent.change(screen.getByLabelText("Résultat : Freins efficaces"), { target: { value: "NON_COMPLIANT" } });
  fireEvent.change(screen.getByLabelText("Constat : Freins efficaces"), { target: { value: "Course de pédale longue" } });
  fireEvent.click(screen.getByRole("button", { name: "Enregistrer sur l'appareil" }));
  await waitFor(() => expect(queueInspection).toHaveBeenCalledOnce());
  const [account, body, summary] = vi.mocked(queueInspection).mock.calls[0]!;
  expect(account).toEqual({ tenantId: "espace-fictif", userId: "user-1" });
  expect(body).toMatchObject({
    site_id: "site-1",
    hse_checklist_template_id: "tpl-veh",
    vehicle_id: "veh-1",
    area_note: null,
    answers: [
      { item_key: "freins", result: "NON_COMPLIANT", comment: "Course de pédale longue" },
      { item_key: "feux", result: "COMPLIANT", comment: null },
    ],
  });
  expect(summary).toBe("Contrôle engin v3");
  expect(await screen.findByText(/Inspection enregistrée sur l'appareil/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
  expect(call).not.toHaveBeenCalled();
  expect(syncAccount).not.toHaveBeenCalled();
  client.clear();
});

it("mode hors ligne au démarrage : le kit d'un autre compte n'est jamais utilisé", () => {
  setOnline(false);
  storeKit();
  const raw = JSON.parse(localStorage.getItem("minefleet-field-inspection-kit-v1")!);
  localStorage.setItem("minefleet-field-inspection-kit-v1", JSON.stringify({ ...raw, user_account_id: "user-2" }));
  const client = show(<OfflineFieldPage />);
  expect(screen.queryByRole("button", { name: "Réaliser une inspection" })).toBeNull();
  client.clear();
});

const own = (id: string, extra: Partial<OutboxEntry>): OutboxEntry => ({
  operationId: id, tenantId: "espace-fictif", userId: "user-1", siteId: "site-1", endpoint: "/hse/incidents", payload: {},
  createdAt: "2026-11-02T08:00:00Z", status: "pending", attempts: 0, ...extra,
});

it("nomme chaque nature de saisie et ouvre le bon écran", async () => {
  vi.mocked(listForAccount).mockResolvedValue([
    own("m", { endpoint: "/missions/{mission_id}/events", summary: "MIS-000012 · Départ", payload: { mission_id: "mis-1" }, status: "synchronized", serverId: "mis-1", serverReference: "En route à vide" }),
    own("f", { endpoint: "/fuel/issues", summary: "CUVE-1 — CAM-01 — 120 L", status: "synchronized", serverId: "iss-1", serverReference: "sortie 120 L" }),
  ]);
  const client = show(<MyEntriesPage />);
  expect(await screen.findByText("Étape de mission — MIS-000012 · Départ")).toBeTruthy();
  expect(screen.getByText("Demande de ravitaillement — CUVE-1 — CAM-01 — 120 L")).toBeTruthy();
  expect(screen.getAllByRole("link", { name: "Ouvrir" }).map((a) => a.getAttribute("href"))).toEqual(["/missions/mis-1", "/carburant"]);
  expect(document.body.textContent).not.toContain("undefined");
  client.clear();
});

it("garde le contenu d'une saisie refusée lisible et ne l'efface qu'après confirmation", async () => {
  vi.mocked(listForAccount).mockResolvedValue([
    own("r", {
      endpoint: "/fuel/issues", summary: "CUVE-1", status: "rejected", errorCode: "FUEL_STOCK_INSUFFICIENT", errorMessage: "Stock insuffisant dans la cuve.",
      payload: { liters: 120, requested_at: "2026-11-02T08:00:00Z", full_tank: true, vehicle_id: "00000000-dead-beef" },
    }),
  ]);
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  const client = show(<MyEntriesPage />);
  expect((await screen.findByText(/Stock insuffisant dans la cuve/)).textContent).toContain("Rien n'a été enregistré");
  const details = screen.getByText("Contenu saisi").closest("details")!;
  expect(details.open).toBe(true);
  expect(details.textContent).toContain("Litres120");
  expect(details.textContent).toContain("Demandé le02/11/2026 08:00");
  expect(details.textContent).toContain("09/11/2026 08:00"); // sept jours après la saisie
  expect(details.textContent).not.toContain("dead-beef");
  fireEvent.click(screen.getByRole("button", { name: "Retirer de la liste" }));
  expect(confirm).toHaveBeenCalledOnce();
  expect(removeEntry).not.toHaveBeenCalled();
  confirm.mockReturnValue(true);
  vi.mocked(removeEntry).mockResolvedValue(undefined);
  fireEvent.click(screen.getByRole("button", { name: "Retirer de la liste" }));
  await waitFor(() => expect(removeEntry).toHaveBeenCalledOnce());
  client.clear();
});

it("une file vide le dit sur la page dédiée", async () => {
  const client = show(<MyEntriesPage />);
  expect(await screen.findByText("Aucune saisie en attente sur cet appareil.")).toBeTruthy();
  client.clear();
});

it("D-DEL-15a : une saisie jamais tentée n'annonce pas d'effacement à l'expiration, une saisie tentée garde sa date", async () => {
  vi.mocked(listForAccount).mockResolvedValue([
    own("n", { summary: "jamais tentée", payload: { title: "Jamais tentée" } }),
    own("t", { summary: "tentée", payload: { title: "Tentée" }, attempts: 1, errorCode: "NETWORK_ERROR" }),
  ]);
  const client = show(<MyEntriesPage />);
  await screen.findAllByText("Contenu saisi");
  const [never, tried] = screen.getAllByText("Contenu saisi").map((s) => s.closest("details")!.textContent ?? "");
  expect(never).toContain("Jamais encore envoyé : conservé sur l'appareil jusqu'à son envoi ; effacé seulement à la déconnexion.");
  expect(never).not.toContain("si la session expire");
  expect(tried).toContain("Effacé à la déconnexion, ou si la session expire après le 09/11/2026 08:00.");
  client.clear();
});

it("D-DEL-15b : le résultat de la demande de persistance est montré avec la file, et suit son changement", async () => {
  const { requestStoragePersistenceOnce } = await import("../lib/offlineStoragePersistence");
  vi.mocked(listForAccount).mockResolvedValue([own("p", { summary: "en attente", payload: { title: "En attente" } })]);
  const client = show(<MyEntriesPage />);
  await screen.findByText("Contenu saisi");
  expect(screen.queryByTestId("storage-persistence")).toBeNull(); // demande pas encore faite
  await act(async () => {
    await requestStoragePersistenceOnce({ persist: async () => false });
  });
  expect(screen.getByTestId("storage-persistence").textContent).toContain("n'a pas garanti la conservation");
  client.clear();
});
