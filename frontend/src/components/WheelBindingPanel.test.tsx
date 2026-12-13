import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read, type Schemas } from "../api/client";
import { WheelBindingPanel } from "./WheelBindingPanel";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

const sensor = { sensor_id: "c1", site_id: "s1", external_id: "CAPTEUR-1", status: "REGISTERED" } as Schemas["SensorOut"];
const binding = (extra: Partial<Schemas["BindingOut"]>): Schemas["BindingOut"] => ({
  binding_id: "b1", site_id: "s1", sensor_id: "c1", vehicle_id: "v1", vehicle_fleet_number: "CAM-1", tyre_id: null,
  position_code: "AV-G", valid_from: "2026-12-10T08:00:00Z", valid_to: null, created_at: "2026-12-10T08:00:00Z",
  created_by: "u1", closed_at: null, closed_by: null, close_reason: null, ...extra,
});
let bindings: Schemas["BindingOut"][];

beforeEach(() => {
  bindings = [];
  vi.mocked(read).mockImplementation((async (path: string) =>
    path === "/vehicles"
      ? { items: [{ vehicle_id: "v1", fleet_number: "CAM-1", status: "AVAILABLE" }, { vehicle_id: "v2", fleet_number: "CAM-2", status: "RETIRED" }], total: 2 }
      : { items: bindings, total: bindings.length }) as never);
  vi.mocked(call).mockReset();
  vi.mocked(call).mockResolvedValue({} as never);
});
afterEach(cleanup);

function show(canManage = true, shown = sensor) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  // Fuseau décalé volontairement : l'heure saisie est celle du site, pas celle du navigateur.
  render(<QueryClientProvider client={client}><WheelBindingPanel sensor={shown} canManage={canManage} timeZone="Africa/Johannesburg" /></QueryClientProvider>);
}

it("enregistre une pose à l'heure du site", async () => {
  show();
  expect(await screen.findByText(/n'est posé sur aucune roue/)).toBeTruthy();
  expect(screen.queryByRole("form", { name: "Déposer le capteur" })).toBeNull();
  const form = within(screen.getByRole("form", { name: "Poser le capteur" }));
  await form.findByRole("option", { name: "CAM-1" });
  expect(form.queryByRole("option", { name: "CAM-2" })).toBeNull();
  fireEvent.change(form.getByLabelText("Engin"), { target: { value: "v1" } });
  fireEvent.change(form.getByLabelText("Position"), { target: { value: " av-g " } });
  fireEvent.change(form.getByLabelText("Posé le"), { target: { value: "2026-12-12T10:00" } });
  fireEvent.click(form.getByRole("button", { name: "Enregistrer la pose" }));
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/iot/wheel-bindings", {
    body: { sensor_id: "c1", vehicle_id: "v1", position_code: "AV-G", valid_from: "2026-12-12T08:00:00.000Z", replace: false },
  }));
});

it("enregistre une dépose motivée et montre l'historique", async () => {
  bindings = [
    binding({}),
    binding({ binding_id: "b0", vehicle_fleet_number: "CAM-9", valid_to: "2026-12-09T08:00:00Z", close_reason: "TYRE_DISMOUNTED" }),
  ];
  show();
  expect(await screen.findByText("CAM-1 · AV-G")).toBeTruthy();
  expect(screen.getByText(/aucun pneu suivi à cette position/)).toBeTruthy();
  expect(screen.getByText(/CAM-9 · AV-G/).textContent).toContain("(Pneu démonté)");
  const form = within(screen.getByRole("form", { name: "Déposer le capteur" }));
  // Les motifs posés par l'application ne sont pas proposés.
  expect(form.queryByRole("option", { name: "Remplacé" })).toBeNull();
  fireEvent.change(form.getByLabelText("Déposé le"), { target: { value: "2026-12-12T10:00" } });
  fireEvent.change(form.getByLabelText("Motif"), { target: { value: "SENSOR_FAILED" } });
  fireEvent.click(form.getByRole("button", { name: "Enregistrer la dépose" }));
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/iot/wheel-bindings/{binding_id}/close", {
    path: { binding_id: "b1" }, body: { valid_to: "2026-12-12T08:00:00.000Z", reason: "SENSOR_FAILED" },
  }));
});

it("affiche le refus du serveur et relit l'état", async () => {
  bindings = [binding({})];
  vi.mocked(call).mockRejectedValue(new ApiError(409, { code: "CONFLICT", message_fr: "Cette association est déjà close.", details: null, request_id: null }));
  show();
  const form = within(await screen.findByRole("form", { name: "Déposer le capteur" }));
  fireEvent.change(form.getByLabelText("Motif"), { target: { value: "OTHER" } });
  fireEvent.click(form.getByRole("button", { name: "Enregistrer la dépose" }));
  expect((await screen.findByRole("alert")).textContent).toContain("déjà close");
  await waitFor(() => expect(vi.mocked(read).mock.calls.filter(([path]) => path === "/iot/wheel-bindings")).toHaveLength(2));
});

it("reste en lecture seule sans la permission, sans charger les engins", async () => {
  bindings = [binding({})];
  show(false);
  expect(await screen.findByText("CAM-1 · AV-G")).toBeTruthy();
  expect(screen.queryByRole("form")).toBeNull();
  expect(vi.mocked(read).mock.calls.some(([path]) => path === "/vehicles")).toBe(false);
});

it("un capteur retiré peut être déposé mais plus posé", async () => {
  bindings = [binding({})];
  show(true, { ...sensor, status: "RETIRED" });
  expect(await screen.findByRole("form", { name: "Déposer le capteur" })).toBeTruthy();
  expect(screen.queryByRole("form", { name: "Poser le capteur" })).toBeNull();
});
