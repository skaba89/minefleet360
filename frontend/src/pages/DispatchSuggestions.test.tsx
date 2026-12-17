import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { call, read } from "../api/client";
import { MissionsPage } from "./MissionsPage";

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

const assignment = (id: string, fleet: string) => ({
  vehicle_assignment_id: id, vehicle_fleet_number: fleet, driver_display_name: `Conducteur ${fleet}`,
  site_id: "s1", status: "ACTIVE",
});
const suggestion = {
  vehicle_assignment_id: "a1", vehicle_id: "v1", driver_id: "d1", rank: null, eta_seconds: null,
  reasons: ["Suggestion à valider par un régulateur : aucune affectation n'est créée"],
  constraints_met: ["Habilitations du conducteur valides"],
  constraints_not_evaluated: ["Capacité de charge : non vérifiée"],
  requires_human_validation: true,
};
let suggestions: unknown[] = [suggestion];

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter><MissionsPage /></MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  suggestions = [suggestion];
  vi.mocked(call).mockReset();
  vi.mocked(read).mockReset().mockImplementation((async (path: string, opts?: { query?: { status?: string } }) => {
    if (path === "/sites/{site_id}/dispatch/suggestions") {
      return {
        site_id: "s1", generated_at: "2026-12-17T08:00:00Z", requires_human_validation: true,
        notice: "Suggestion à valider par un humain : aucune affectation ni mission n'est créée",
        ranking: "Aucun classement", baseline_comparison: "Comparaison non calculée",
        suggestions,
        excluded: [{ vehicle_assignment_id: "a2", vehicle_id: "v2", driver_id: "d2", reasons: ["Engin non disponible"] }],
      };
    }
    if (path === "/vehicle-assignments") {
      return { items: opts?.query?.status === "ACTIVE" ? [assignment("a1", "CAM-01"), assignment("a2", "CAM-02")] : [] };
    }
    if (path === "/missions") return { items: [], total: 0 };
    return [];
  }) as never);
});
afterEach(cleanup);

it("pré-remplit l'affectation suggérée sans créer de mission", async () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: "Nouvelle mission" }));
  expect(await screen.findByText(/Suggestion à valider par un humain/)).toBeTruthy();
  expect(read).toHaveBeenCalledWith("/sites/{site_id}/dispatch/suggestions", { path: { site_id: "s1" } });
  expect(await screen.findByText("CAM-01 — Conducteur CAM-01", { selector: "strong" })).toBeTruthy();
  expect(screen.getByText("Habilitations du conducteur valides")).toBeTruthy();
  expect(screen.getByText(/CAM-02 — Conducteur CAM-02 : Engin non disponible/)).toBeTruthy();

  const select = screen.getByLabelText("Véhicule et conducteur (affectation)") as HTMLSelectElement;
  expect(select.value).toBe("");
  fireEvent.click(screen.getByRole("button", { name: "Reprendre dans le formulaire" }));
  expect(select.value).toBe("a1");
  expect(screen.getByRole("button", { name: "Repris dans le formulaire" })).toBeTruthy();
  // Aucune écriture : la création reste un clic explicite sur « Créer la mission ».
  expect(call).not.toHaveBeenCalled();
});

it("annonce l'absence de suggestion sans erreur", async () => {
  suggestions = [];
  show();
  fireEvent.click(screen.getByRole("button", { name: "Nouvelle mission" }));
  expect(await screen.findByText("Aucun engin éligible à suggérer sur ce site pour le moment.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Reprendre dans le formulaire" })).toBeNull();
});
