/** Décision D4-B (31-12) : le régulateur rouvre une mission terminée, motif obligatoire, dans les 72 h. */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { call } from "../api/client";
import { canStillReopen, REOPEN_WINDOW_MS } from "../lib/missionReopen";
import { installFakeIndexedDb } from "../lib/offlineTestIndexedDb";
import { MissionDetailPage } from "./MissionDetailPage";

const MISSION = "99999999-9999-4999-8999-999999999999";
const HOUR = 3600 * 1000;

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

function completedAgo(ms: number) {
  const at = new Date(Date.now() - ms).toISOString();
  return {
    mission_id: MISSION, site_id: "s1", vehicle_assignment_id: "aff-1", vehicle_fleet_number: "CAM-01",
    status: "COMPLETED", rotations_completed: 1, rotations: [], origin_name: "Carrière", destination_name: "Port",
    events: [{ mission_event_id: "e1", event_type: "COMPLETED", occurred_at: at, recorded_at: at }],
  };
}

function showMission(mission: object) {
  vi.mocked(call).mockImplementation((async (method: string) => {
    if (method === "get") return { data: mission, etag: '"1"' };
    return { data: { ...mission, status: "EN_ROUTE_EMPTY" }, etag: '"2"' };
  }) as never);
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
});
afterEach(() => {
  cleanup();
  uninstall();
  vi.mocked(call).mockReset();
  localStorage.clear();
});

it("propose la réouverture jusqu'à 72 h après la DERNIÈRE fin, jamais avant la fin", () => {
  const now = Date.parse("2026-12-31T12:00:00Z");
  const end = (h: number) => ({ event_type: "COMPLETED", occurred_at: new Date(now - h * HOUR).toISOString() });
  expect(canStillReopen({ status: "COMPLETED", events: [end(71)] }, now)).toBe(true);
  expect(canStillReopen({ status: "COMPLETED", events: [end(73)] }, now)).toBe(false);
  expect(canStillReopen({ status: "COMPLETED", events: [end(200), end(1)] }, now)).toBe(true);
  expect(canStillReopen({ status: "EN_ROUTE_EMPTY", events: [end(1)] }, now)).toBe(false);
  expect(canStillReopen({ status: "COMPLETED", events: [] }, now)).toBe(false);
  expect(REOPEN_WINDOW_MS).toBe(72 * HOUR);
});

it("rouvre une mission terminée avec un motif, envoyé au serveur", async () => {
  showMission(completedAgo(2 * HOUR));
  fireEvent.click(await screen.findByTestId("mission-reopen"));
  fireEvent.click(await screen.findByRole("button", { name: "Rouvrir" }));
  await waitFor(() =>
    expect(vi.mocked(call)).toHaveBeenCalledWith(
      "post",
      "/missions/{mission_id}/events",
      expect.objectContaining({
        path: { mission_id: MISSION },
        body: expect.objectContaining({ event_type: "REOPENED", reason_code: "ENTRY_ERROR", deferred: false }),
      }),
    ),
  );
});

it("ne propose plus la réouverture au-delà de 72 h", async () => {
  showMission(completedAgo(73 * HOUR));
  expect(await screen.findByRole("heading", { level: 1, name: /Carrière/ })).toBeTruthy();
  expect(screen.queryByTestId("mission-reopen")).toBeNull();
});
