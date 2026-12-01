import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, call, read } from "../api/client";
import { ErrorMessage } from "../components/common";
import { AssignmentsPage } from "./AssignmentsPage";

vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ grants: [] }) }));
vi.mock("../lib/permissions", () => ({ can: () => true }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", sites: [{ site_id: "s1", code: "BOKE" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  call: vi.fn(),
}));

// L'API renvoie un motif par document exigé, sans identifiant : le même code peut revenir plusieurs fois.
const MISSING = "Document exigé du véhicule jamais saisi";
const issue = { code: "VEHICLE_DOCUMENT_MISSING", date: null };
const named = { ...issue, doc_type: "TECHNICAL_INSPECTION" };
const assignment = {
  vehicle_assignment_id: "a1", vehicle_fleet_number: "CAM-01", driver_display_name: "Conducteur fictif",
  driver_employee_number: "E1", site_id: "s1", valid_from: "2026-11-01T08:00:00Z", valid_to: null, status: "ACTIVE",
  row_version: 1, compliance: { status: "NON_COMPLIANT", reasons: [issue], warnings: [issue] }, warnings: [issue, issue],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><AssignmentsPage /></QueryClientProvider>);
}

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  vi.mocked(read).mockReset().mockImplementation((async (path: string) => ({
    items:
      path === "/vehicles"
        ? [{ vehicle_id: "v1", fleet_number: "CAM-01", registration_number: null, site_id: "s1" }]
        : path === "/drivers"
          ? [{ driver_id: "d1", last_name: "Fictif", first_name: "Conducteur", employee_number: "E1" }]
          : [assignment],
    total: 1,
  })) as never);
  vi.mocked(call).mockReset().mockResolvedValue({ data: assignment, etag: null } as never);
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it("liste : affiche chaque motif répété, sans clé React en double", async () => {
  show();
  expect(await screen.findAllByText(MISSING)).toHaveLength(2);
  expect(console.error).not.toHaveBeenCalled();
});

it("liste : nomme le document quand l'API le transmet", async () => {
  vi.mocked(read).mockResolvedValue({ items: [{ ...assignment, compliance: { status: "NON_COMPLIANT", reasons: [named], warnings: [] } }], total: 1 } as never);
  show();
  expect(await screen.findByText(`${MISSING} : Visite technique`)).toBeTruthy();
});

it("création : affiche chaque avertissement répété, sans clé React en double", async () => {
  vi.mocked(read).mockImplementation((async (path: string) => ({
    items:
      path === "/vehicles"
        ? [{ vehicle_id: "v1", fleet_number: "CAM-01", registration_number: null, site_id: "s1" }]
        : path === "/drivers"
          ? [{ driver_id: "d1", last_name: "Fictif", first_name: "Conducteur", employee_number: "E1" }]
          : [],
    total: 0,
  })) as never);
  show();
  fireEvent.click(screen.getByRole("button", { name: "Nouvelle affectation" }));
  await screen.findByRole("option", { name: "CAM-01" });
  fireEvent.change(screen.getByLabelText("Véhicule disponible"), { target: { value: "v1" } });
  await screen.findByRole("option", { name: /FICTIF/ });
  fireEvent.change(screen.getByLabelText("Conducteur actif du même site"), { target: { value: "d1" } });
  fireEvent.submit(screen.getByRole("form", { name: "Nouvelle affectation" }));
  const done = (await screen.findByText(/Affectation enregistrée/)).parentElement!;
  expect(within(done).getAllByText(MISSING)).toHaveLength(2);
  expect(console.error).not.toHaveBeenCalled();
});

it("refus : les motifs répétés suivent chaque réponse, sans clé React en double", () => {
  const refusal = (reasons: object[]) =>
    new ApiError(422, { code: "INELIGIBLE", message_fr: "Affectation refusée", details: { reasons }, request_id: null } as never);
  const { rerender } = render(<ErrorMessage error={refusal([issue, issue, issue])} />);
  expect(screen.getAllByText(MISSING)).toHaveLength(3);
  rerender(<ErrorMessage error={refusal([issue])} />);
  expect(screen.getAllByText(MISSING)).toHaveLength(1);
  rerender(<ErrorMessage error={refusal([{ code: "VEHICLE_DOCUMENT_EXPIRED", date: "2026-11-01" }])} />);
  expect(screen.queryByText(MISSING)).toBeNull();
  rerender(<ErrorMessage error={refusal([{ ...issue, doc_type: "INSURANCE" }, { ...issue, doc_type: "REGISTRATION" }])} />);
  expect(screen.getAllByRole("listitem").map((item) => item.textContent)).toEqual([`${MISSING} : Assurance`, `${MISSING} : Carte grise`]);
  expect(console.error).not.toHaveBeenCalled();
});
