import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read, type Schemas } from "../api/client";
import { AnomalyOwnerPanel } from "./AnomalyOwnerPanel";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

const assignment = (id: string, user: string, reason: string | null = null): Schemas["AnomalyAssignmentOut"] => ({
  fuel_pump_anomaly_assignment_id: id, assignee_user_id: user, assignee_name: `Nom ${user}`, actor_user_id: "u9", reason, assigned_at: "2026-12-13T10:00:00Z",
});
const entry = (extra: Partial<Schemas["AnomalyCaseOut"]>) =>
  ({ fuel_pump_anomaly_case_id: "c1", status: "OPEN", assignment: null, ...extra }) as Schemas["AnomalyCaseOut"];
let history: Schemas["AnomalyAssignmentOut"][];

beforeEach(() => {
  history = [];
  vi.mocked(read).mockReset();
  vi.mocked(read).mockImplementation((async (path: string) =>
    path.endsWith("/assignees")
      ? { items: [{ user_account_id: "u1", display_name: "Nom u1" }, { user_account_id: "u2", display_name: "Nom u2" }] }
      : { items: history, total: history.length }) as never);
  vi.mocked(call).mockReset();
  vi.mocked(call).mockResolvedValue({} as never);
});
afterEach(cleanup);

function show(shown = entry({}), canManage = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><AnomalyOwnerPanel entry={shown} canManage={canManage} timeZone="Africa/Conakry" /></QueryClientProvider>);
}
const body = () => (vi.mocked(call).mock.lastCall![2] as { body: unknown }).body;

it("désigne une première personne sans motif", async () => {
  show();
  expect(screen.getByText("Personne n'est désigné.")).toBeTruthy();
  await screen.findByRole("option", { name: "Nom u1" });
  fireEvent.change(screen.getByLabelText("Désigner"), { target: { value: "u1" } });
  fireEvent.click(screen.getByRole("button", { name: "Désigner" }));
  await waitFor(() => expect(body()).toEqual({ assignee_user_id: "u1", current_assignment_id: null, reason: null }));
});

it("exige un motif pour remplacer, et montre le refus du serveur", async () => {
  history = [assignment("a2", "u1", "Absence prolongée"), assignment("a1", "u2")];
  vi.mocked(call).mockRejectedValue(new ApiError(409, { code: "CONFLICT", message_fr: "Conflit.", details: null, request_id: null }));
  show(entry({ assignment: history[0] }));
  expect(await screen.findByText("Absence prolongée")).toBeTruthy();
  await screen.findByRole("option", { name: "Nom u2" });
  expect(screen.queryByRole("option", { name: "Nom u1" })).toBeNull();
  fireEvent.change(screen.getByLabelText("Remplacer par"), { target: { value: "u2" } });
  const button = screen.getByRole<HTMLButtonElement>("button", { name: "Remplacer" });
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Motif du remplacement"), { target: { value: "Retour de congé" } });
  fireEvent.click(button);
  await waitFor(() => expect(body()).toEqual({ assignee_user_id: "u2", current_assignment_id: "a2", reason: "Retour de congé" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Conflit.");
});

it("reste en lecture seule sans droit de gestion ou sur un dossier clôturé", async () => {
  show(entry({ assignment: assignment("a1", "u1") }), false);
  cleanup();
  show(entry({ status: "CLOSED", assignment: assignment("a1", "u1") }));
  expect(await screen.findByText("Nom u1")).toBeTruthy();
  expect(screen.queryByRole("form")).toBeNull();
  expect(vi.mocked(read).mock.calls.some(([path]) => path.endsWith("/assignees"))).toBe(false);
});
