import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { call, read } from "../api/client";
import type { QualityAnomaly, QualityThreshold } from "../lib/dataQuality";
import { DataQualityPage } from "./DataQualityPage";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [];
let siteId: string | null = null;
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId, sites: [{ site_id: "s1", code: "FOSSE" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn(), binaryRequest: vi.fn(),
}));

const lineage = {
  check_code: "GPS_WITHOUT_ASSIGNMENT", check_version: 1, domain: "GPS", rule: "Positions hors affectation",
  data_source: "fleet_gps_position, vehicle_assignment", period_start: "2026-11-13T10:00:00Z", period_end: "2026-12-13T10:00:00Z",
  parameters: [{ code: "tolerance_minutes", value: 30, unit: "min", origin: "VALEUR_DE_TRAVAIL" }],
} as const;
const anomaly: QualityAnomaly = {
  anomaly_id: "a1", site_id: "s1", entity_id: "v1", reference: "PARC-001", status: "OPEN", assignee: null, version: 1,
  detected_at: "2026-12-13T10:00:00Z", updated_at: "2026-12-13T10:00:00Z", lineage: { ...lineage, parameters: [...lineage.parameters] },
};
const threshold: QualityThreshold = {
  check_code: "GPS_WITHOUT_ASSIGNMENT", parameter_code: "tolerance_minutes", label: "Tolérance", unit: "min", value: 30,
  default_value: 30, minimum: 0, maximum: 720, origin: "VALEUR_DE_TRAVAIL", set_at: null, reason: null,
};

function replies() {
  vi.mocked(read).mockImplementation(async (path: string) => {
    if (path === "/data-quality/report") {
      return { checks: [], not_authorized: [], period_days: 30, generated_at: "2026-12-13T10:00:00Z", period_start: "2026-11-13T10:00:00Z" } as never;
    }
    if (path === "/data-quality/anomalies") return { page: 1, page_size: 20, total: 1, items: [anomaly] } as never;
    if (path === "/data-quality/anomalies/{data_quality_anomaly_id}") {
      return {
        ...anomaly,
        events: [{ seq: 1, event_type: "DETECTED", status: "OPEN", assignee: null, comment: null,
          actor: { user_account_id: "u1", display_name: "Responsable A" }, occurred_at: "2026-12-13T10:00:00Z" }],
      } as never;
    }
    if (path === "/data-quality/anomalies/{data_quality_anomaly_id}/assignees") {
      return { items: [{ user_account_id: "u2", display_name: "Responsable B" }] } as never;
    }
    if (path === "/data-quality/thresholds") return { items: [threshold] } as never;
    throw new Error(path);
  });
}

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><DataQualityPage /></MemoryRouter></QueryClientProvider>);
}

async function openAnomalies() {
  fireEvent.click(await screen.findByRole("button", { name: "Voir les anomalies suivies" }));
  return within(await screen.findByRole("region", { name: "Anomalies suivies" }));
}

afterEach(cleanup);

beforeEach(() => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  siteId = "s1";
  vi.mocked(read).mockReset();
  vi.mocked(call).mockReset();
  replies();
});

it("liste les anomalies avec leur lignage et la valeur de travail appliquée", async () => {
  show();
  const panel = await openAnomalies();
  expect(await panel.findByText("PARC-001")).toBeTruthy();
  expect(within(panel.getByRole("row", { name: /PARC-001/ })).getByText("Ouverte")).toBeTruthy();
  fireEvent.click(panel.getByRole("button", { name: "Détail" }));
  expect(await panel.findByText(/Tables lues : fleet_gps_position/)).toBeTruthy();
  expect(panel.getByText(/valeur de travail, non validée/)).toBeTruthy();
  expect(panel.getByText(/Détectée par Responsable A/)).toBeTruthy();
});

it("écarter exige un motif ; la transition envoie la version lue", async () => {
  vi.mocked(call).mockResolvedValue({ data: {}, etag: null } as never);
  show();
  const panel = await openAnomalies();
  fireEvent.click(await panel.findByRole("button", { name: "Détail" }));
  const ignore = await panel.findByRole("button", { name: "Écarter avec ce motif" });
  expect((ignore as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(panel.getByLabelText(/Commentaire/), { target: { value: "Engin en essai hors site" } });
  fireEvent.click(ignore);
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/data-quality/anomalies/{data_quality_anomaly_id}/transitions", {
    path: { data_quality_anomaly_id: "a1" }, body: { action: "IGNORE", version: 1, comment: "Engin en essai hors site" },
  }));
});

it("affecte à une personne éligible et ouvre les anomalies du site choisi", async () => {
  vi.mocked(call).mockResolvedValue({ data: { items: [{ opened: 2, truncated: false }] }, etag: null } as never);
  show();
  const panel = await openAnomalies();
  fireEvent.click(panel.getByRole("button", { name: "Ouvrir les anomalies du site FOSSE (30 jours)" }));
  expect(await panel.findByText(/2 anomalies ouvertes/)).toBeTruthy();
  expect(call).toHaveBeenCalledWith("post", "/data-quality/anomalies/scan", { body: { site_id: "s1", period_days: 30 } });
  fireEvent.click(panel.getByRole("button", { name: "Détail" }));
  await panel.findByRole("option", { name: "Responsable B" });
  fireEvent.change(panel.getByLabelText("Responsable"), { target: { value: "u2" } });
  fireEvent.click(panel.getByRole("button", { name: "Affecter" }));
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/data-quality/anomalies/{data_quality_anomaly_id}/assignments", {
    path: { data_quality_anomaly_id: "a1" }, body: { assignee_user_id: "u2", version: 1 },
  }));
});

it("l'auditeur lit sans traiter ; sans site, pas d'ouverture", async () => {
  grants = [{ role_code: "AUDITOR", scope_type: "TENANT", site_id: null }];
  show();
  let panel = await openAnomalies();
  expect(panel.queryByRole("button", { name: /Ouvrir les anomalies/ })).toBeNull();
  fireEvent.click(await panel.findByRole("button", { name: "Détail" }));
  await panel.findByText(/Tables lues/);
  expect(panel.queryByRole("button", { name: "Marquer résolue" })).toBeNull();
  expect(read).not.toHaveBeenCalledWith("/data-quality/anomalies/{data_quality_anomaly_id}/assignees", expect.anything());
  cleanup();
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  siteId = null;
  show();
  panel = await openAnomalies();
  expect(panel.getByText("Choisissez un site pour ouvrir ses anomalies.")).toBeTruthy();
});

it("les seuils affichent la valeur de travail ; un compte de site ne règle rien", async () => {
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Voir les seuils des contrôles" }));
  const panel = within(await screen.findByRole("region", { name: "Seuils des contrôles" }));
  expect(await panel.findByText("Valeur de travail")).toBeTruthy();
  vi.mocked(call).mockResolvedValue({ data: {}, etag: null } as never);
  fireEvent.click(panel.getByRole("button", { name: "Régler" }));
  fireEvent.change(panel.getByLabelText(/Nouvelle valeur/), { target: { value: "45" } });
  const save = panel.getByRole("button", { name: "Enregistrer" }) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  fireEvent.change(panel.getByLabelText(/Motif/), { target: { value: "Relais radio lent sur la fosse" } });
  fireEvent.click(save);
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/data-quality/thresholds", {
    body: { check_code: "GPS_WITHOUT_ASSIGNMENT", parameter_code: "tolerance_minutes", value: 45, reason: "Relais radio lent sur la fosse" },
  }));
  cleanup();
  grants = [{ role_code: "OPS_MANAGER", scope_type: "SITE", site_id: "s1" }];
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Voir les seuils des contrôles" }));
  const site = within(await screen.findByRole("region", { name: "Seuils des contrôles" }));
  await site.findByText("Valeur de travail");
  expect(site.queryByRole("button", { name: "Régler" })).toBeNull();
});
