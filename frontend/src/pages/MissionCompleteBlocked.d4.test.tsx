/** Décision D4 (29-12) : « Mission terminée » bloquée tant qu'une étape de la mission est refusée sur l'appareil. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { call } from "../api/client";
import { listForAccount, updateEntry } from "../lib/offline-outbox";
import { queueMissionEvent, rejectedEventsOf } from "../lib/offlineMissionEvents";
import { installFakeIndexedDb } from "../lib/offlineTestIndexedDb";
import { MissionDetailPage } from "./MissionDetailPage";

const USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const MISSION = "99999999-9999-4999-8999-999999999999";
const OTHER = "88888888-8888-4888-8888-888888888888";
const account = { tenantId: "societe-alpha", userId: USER };

vi.mock("../lib/connectivity", async (original) => ({
  ...(await original<typeof import("../lib/connectivity")>()),
  useConnectivity: () => true,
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
  mission_id: MISSION, site_id: "s1", vehicle_assignment_id: "aff-1", vehicle_fleet_number: "CAM-01",
  status: "EN_ROUTE_EMPTY", rotations_completed: 1, rotations: [], events: [], origin_name: "Carrière", destination_name: "Port",
};

async function refusedStep(missionId: string) {
  const entry = await queueMissionEvent(account, { ...mission, mission_id: missionId }, "LOADED", "CAM-01 — Chargement terminé");
  await updateEntry({ ...entry, status: "rejected", attempts: 1, errorCode: "MISSION_STATE_INVALID", errorMessage: "Étape incompatible avec l'état de la mission." });
}

function showMission() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/missions/${MISSION}`]}>
        <Routes><Route path="/missions/:missionId" element={<MissionDetailPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

let uninstall: () => void = () => undefined;
beforeEach(() => {
  uninstall = installFakeIndexedDb();
  vi.mocked(call).mockImplementation((async (method: string) => {
    if (method === "get") return { data: mission, etag: '"1"' };
    throw new Error("aucun envoi attendu");
  }) as never);
});
afterEach(() => {
  cleanup();
  uninstall();
  vi.mocked(call).mockReset();
  localStorage.clear();
});

it("ne retient que les étapes refusées de cette mission", async () => {
  await refusedStep(MISSION);
  await refusedStep(OTHER);
  await queueMissionEvent(account, mission, "ARRIVED_LOADING", "en attente");
  const refused = rejectedEventsOf(await listForAccount(account), MISSION);
  expect(refused.map((e) => e.payload.event_type)).toEqual(["LOADED"]);
});

it("sans étape refusée, « Mission terminée » est proposée", async () => {
  showMission();
  const done = await screen.findByRole("button", { name: "Mission terminée" });
  expect((done as HTMLButtonElement).disabled).toBe(false);
  expect(screen.queryByTestId("mission-refused-steps")).toBeNull();
});

it("étape refusée : bouton bloqué avec le motif, débloqué une fois la saisie retirée", async () => {
  await refusedStep(MISSION);
  showMission();
  const notice = await screen.findByTestId("mission-refused-steps");
  expect(notice.textContent).toContain("1 étape(s) de cette mission refusée(s)");
  expect(notice.textContent).toContain("Chargement terminé : Étape incompatible avec l'état de la mission.");
  await waitFor(() => expect((screen.getByRole("button", { name: "Mission terminée" }) as HTMLButtonElement).disabled).toBe(true));
  fireEvent.click(screen.getByRole("button", { name: "Mission terminée" }));
  expect(vi.mocked(call).mock.calls.filter(([method]) => method === "post")).toHaveLength(0);
  vi.spyOn(window, "confirm").mockReturnValue(true);
  fireEvent.click(await screen.findByRole("button", { name: "Retirer de la liste" }));
  await waitFor(() => expect(screen.queryByTestId("mission-refused-steps")).toBeNull());
  expect((screen.getByRole("button", { name: "Mission terminée" }) as HTMLButtonElement).disabled).toBe(false);
});
