/** P14-06 : ce que l'écran dit quand l'appareil ne peut pas garder ou envoyer une saisie (file IndexedDB factice). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, setAccessToken } from "../api/client";
import { queueIncident } from "../lib/hseOfflineSync";
import { listForAccount } from "../lib/offline-outbox";
import { failWritesAtCommit, installFakeIndexedDb } from "../lib/offlineTestIndexedDb";
import { OfflineIncidentQueue } from "./HseOffline";
import { MissionDetailPage } from "./MissionDetailPage";
import { OfflineWorkOrderDrafts } from "./OfflineWorkOrderDrafts";

const USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const MISSION = "99999999-9999-4999-8999-999999999999";
const account = { tenantId: "societe-alpha", userId: USER };

let online = true;
vi.mock("../lib/connectivity", async (original) => ({
  ...(await original<typeof import("../lib/connectivity")>()),
  useConnectivity: () => online,
}));
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({
    workspace_code: "societe-alpha",
    user_account_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    timezone: "Africa/Conakry",
    grants: [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "s1" }],
  }),
  useAuth: () => ({}),
}));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ timezoneOf: () => "Africa/Conakry" }) }));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  call: vi.fn(),
  read: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 200 }),
}));

const mission = {
  mission_id: MISSION, site_id: "s1", vehicle_assignment_id: "aff-1", vehicle_fleet_number: "CAM-01", status: "ASSIGNED",
  rotations_completed: 0, rotations: [], events: [], origin_name: "Carrière", destination_name: "Port",
};

function show(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[`/missions/${MISSION}`]}>{node}</MemoryRouter></QueryClientProvider>);
}
const showMission = () => show(<Routes><Route path="/missions/:missionId" element={<MissionDetailPage />} /></Routes>);

/** Fiche servie en lecture ; chaque envoi d'étape échoue par une coupure. */
function lostReplies() {
  vi.mocked(call).mockImplementation((async (method: string) => {
    if (method === "get") return { data: mission, etag: '"1"' };
    throw new ApiError(0, { code: "NETWORK_ERROR", message_fr: "Réseau indisponible", details: null, request_id: null });
  }) as never);
}

let uninstall: () => void = () => undefined;
let restore: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  online = true;
  lostReplies();
});
afterEach(() => {
  cleanup();
  restore();
  restore = () => undefined;
  uninstall();
  setAccessToken(null);
  vi.mocked(call).mockReset();
  localStorage.clear();
});

it("étape de mission hors ligne, stockage plein : l'échec est affiché, rien n'est annoncé en attente", async () => {
  online = false;
  showMission();
  const button = await screen.findByRole("button", { name: "Départ" });
  restore = failWritesAtCommit();
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain("stockage de cet appareil est plein");
  expect(screen.queryByText(/étape\(s\) saisie\(s\)/)).toBeNull();
  expect(await listForAccount(account)).toEqual([]);
});

it("étape de mission, réponse perdue et stockage plein : échec affiché ; le nouvel essai garde le même identifiant", async () => {
  showMission();
  const button = await screen.findByRole("button", { name: "Départ" });
  restore = failWritesAtCommit();
  fireEvent.click(button);
  expect((await screen.findByRole("alert")).textContent).toContain("stockage de cet appareil est plein");
  restore();
  fireEvent.click(screen.getByRole("button", { name: "Départ" }));
  await waitFor(async () => expect(await listForAccount(account)).toHaveLength(1));
  const ids = vi.mocked(call).mock.calls
    .filter(([method]) => method === "post")
    .map(([, , options]) => (options as unknown as { body: { client_event_id: string } }).body.client_event_id);
  expect(ids).toHaveLength(2);
  expect(new Set([...ids, (await listForAccount(account))[0]!.operationId]).size).toBe(1);
});

it("navigateur sans verrou entre onglets : l'écran ne prétend pas qu'un autre onglet envoie", async () => {
  const claims = btoa(JSON.stringify({ sub: USER })).replace(/=+$/, "");
  setAccessToken(`x.${claims}.x`);
  await queueIncident(account, { site_id: "s1", category: "NEAR_MISS", title: "Constat fictif" } as never);
  expect((navigator as { locks?: unknown }).locks).toBeUndefined();
  show(<OfflineIncidentQueue account={account} canSync canOpen timeZone="Africa/Conakry" />);
  expect(await screen.findByText(/Ce navigateur ne permet pas l'envoi automatique/)).toBeTruthy();
  expect(screen.queryByText(/autre onglet/)).toBeNull();
});

it("notes d'atelier : l'écran annonce qu'elles sont effacées à la déconnexion et à l'expiration de la session", async () => {
  show(<OfflineWorkOrderDrafts workOrderId="44444444-4444-4444-8444-444444444444" />);
  expect(await screen.findByText(/effacés à la déconnexion et si votre session expire/)).toBeTruthy();
});
