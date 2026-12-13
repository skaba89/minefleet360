import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read } from "../api/client";
import { GpsQuarantinePanel } from "./GpsQuarantinePanel";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

let pending: string[];
const point = (id: string) => ({
  quarantine_id: id, device_id: "TRACEUR-1", latitude: 10, longitude: -12, recorded_at: "2027-12-13T10:00:00Z",
  received_at: "2026-12-13T10:00:00Z", status: "PENDING",
});

beforeEach(() => {
  pending = ["q1", "q2"];
  vi.mocked(read).mockReset();
  vi.mocked(read).mockImplementation((async () => pending.map(point)) as never);
  vi.mocked(call).mockReset();
  vi.mocked(call).mockImplementation((async (_method: string, _path: string, options: { path: { quarantine_id: string } }) => {
    pending = pending.filter((id) => id !== options.path.quarantine_id);
  }) as never);
});
afterEach(cleanup);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(<QueryClientProvider client={client}><GpsQuarantinePanel vehicleId="v1" timeZone="Africa/Conakry" /></QueryClientProvider>);
}

it("rejette les positions affichées avec un motif obligatoire, puis disparaît", async () => {
  show();
  const button = await screen.findByRole("button", { name: "Rejeter les 2 positions affichées" });
  expect(vi.mocked(read).mock.lastCall![1]).toMatchObject({ query: { pending_only: true } });
  expect((button as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Motif du rejet"), { target: { value: "  Horloge du traceur fausse " } });
  fireEvent.click(button);
  await waitFor(() => expect(screen.queryByRole("region", { name: "Positions GPS en quarantaine" })).toBeNull());
  expect(vi.mocked(call).mock.calls.map((c) => c[2])).toEqual([
    { path: { vehicle_id: "v1", quarantine_id: "q1" }, body: { reason: "Horloge du traceur fausse" } },
    { path: { vehicle_id: "v1", quarantine_id: "q2" }, body: { reason: "Horloge du traceur fausse" } },
  ]);
});

it("montre l'erreur et ce qui reste à décider après un échec partiel", async () => {
  const accept = vi.mocked(call).getMockImplementation()!;
  vi.mocked(call).mockImplementationOnce(accept).mockRejectedValueOnce(
    new ApiError(409, { code: "CONFLICT", message_fr: "Déjà traité.", details: null, request_id: null }),
  );
  show();
  fireEvent.change(await screen.findByLabelText("Motif du rejet"), { target: { value: "Horloge" } });
  fireEvent.click(screen.getByRole("button", { name: "Rejeter les 2 positions affichées" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Déjà traité.");
  expect(await screen.findByRole("button", { name: "Rejeter la position" })).toBeTruthy();
});

it("n'affiche rien sans position en attente", async () => {
  pending = [];
  const { container } = show();
  await waitFor(() => expect(read).toHaveBeenCalled());
  expect(container.textContent).toBe("");
});
