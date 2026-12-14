import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, read } from "../api/client";
import type { QualityCheck, QualityReport } from "../lib/dataQuality";
import { DataQualityPage } from "./DataQualityPage";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [];
let siteId: string | null = null;
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId, sites: [{ site_id: "s1", code: "FOSSE" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const check = (extra: Partial<QualityCheck>): QualityCheck => ({
  code: "VEHICLE_WITHOUT_RATED_PAYLOAD", domain: "FLEET", period_bound: false, examined: 10, to_review: 0,
  status: "CLEAR", examples: [], ...extra,
});
const reply = (checks: QualityCheck[], not_authorized: QualityReport["not_authorized"] = []) =>
  vi.mocked(read).mockResolvedValue({
    checks, not_authorized, period_days: 30, generated_at: "2026-12-13T10:00:00Z", period_start: "2026-11-13T10:00:00Z",
  } as never);
const card = (name: string) => within(screen.getByRole("heading", { name }).closest("li")!);

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><DataQualityPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  siteId = null;
  vi.mocked(read).mockReset();
});
afterEach(cleanup);

it("distingue à revoir, aucun écart et rien à examiner", async () => {
  reply([
    check({ to_review: 7, status: "TO_REVIEW", examples: [{ entity_id: "v1", reference: "CAM-1", site_id: "s1" }] }),
    check({ code: "VEHICLE_WITHOUT_METER_READING", examined: 1 }),
    check({ code: "GPS_CLOCK_SUSPECT", domain: "GPS", period_bound: true, examined: 0, status: "NO_DATA" }),
  ]);
  show();
  await screen.findByRole("list", { name: "Contrôles de qualité" });
  const payload = card("Engins sans charge utile renseignée");
  expect(payload.getByText("À revoir")).toBeTruthy();
  expect(payload.getByText("7 à revoir sur 10 engins")).toBeTruthy();
  expect(payload.getByRole("link", { name: "CAM-1" }).getAttribute("href")).toBe("/vehicules/v1");
  expect(payload.getByText(/FOSSE/)).toBeTruthy();
  expect(payload.getByText("Une surcharge ne peut pas être détectée à la pesée.")).toBeTruthy();
  // Le nombre complet reste visible quand les exemples sont limités.
  expect(payload.getByText("Et 6 autres, non affichés ici.")).toBeTruthy();
  const meter = card("Engins sans aucun relevé de compteur");
  expect(meter.getByText("Aucun écart constaté")).toBeTruthy();
  expect(meter.getByText("0 à revoir sur 1 engin")).toBeTruthy();
  expect(meter.queryByRole("link")).toBeNull();
  // La conséquence d'un écart n'est pas annoncée quand il n'y en a pas.
  expect(meter.queryByText(/ne peuvent pas être calculés/)).toBeNull();
  const gps = card("Engins dont l'horloge GPS est suspecte");
  expect(gps.getByText("Rien à examiner")).toBeTruthy();
  expect(gps.getByText("Aucune donnée : ce contrôle ne permet pas de conclure.")).toBeTruthy();
  expect(gps.queryByText("Aucun écart constaté")).toBeNull();
  // Ni note, ni pourcentage.
  expect(screen.queryByText(/score|%|\/100/i)).toBeNull();
});

it("annonce les contrôles que le rôle ne peut pas exécuter", async () => {
  reply([check({})], ["WEIGHING_ENTERED_MANUALLY"]);
  show();
  const note = within(await screen.findByRole("note", { name: "Contrôles non exécutés" }));
  expect(note.getByText("Pesées saisies à la main")).toBeTruthy();
});

it("interroge le site et la période choisis", async () => {
  siteId = "s1";
  reply([check({})]);
  show();
  await screen.findByRole("list", { name: "Contrôles de qualité" });
  expect(read).toHaveBeenLastCalledWith("/data-quality/report", { query: { site_id: "s1", period_days: 30 } });
  fireEvent.change(screen.getByLabelText("Période"), { target: { value: "90" } });
  await waitFor(() => expect(read).toHaveBeenLastCalledWith("/data-quality/report", { query: { site_id: "s1", period_days: 90 } }));
});

it("refuse un rôle sans permission, sans appeler le serveur", () => {
  grants = [{ role_code: "MECHANIC", scope_type: "TENANT", site_id: null }];
  show();
  expect(screen.getByRole("alert").textContent).toContain("Vous n'avez pas accès à cette page.");
  expect(read).not.toHaveBeenCalled();
});

it("affiche l'erreur du serveur au lieu d'un rapport vide", async () => {
  vi.mocked(read).mockRejectedValue(new ApiError(503, { code: "UNAVAILABLE", message_fr: "Service indisponible.", request_id: null } as never));
  show();
  expect((await screen.findByRole("alert")).textContent).toContain("Service indisponible.");
  expect(screen.queryByRole("list", { name: "Contrôles de qualité" })).toBeNull();
});

it.each([
  [{ source: "AI", model: "qwen", fallback: null }, /Rédigé par un modèle d'intelligence artificielle \(qwen\)/],
  [{ source: "RULES", model: null, fallback: "DISABLED" }, /sans intelligence artificielle/],
  [{ source: "RULES", model: null, fallback: "UNAVAILABLE" }, /Assistant de rédaction indisponible/],
  [{ source: "RULES", model: null, fallback: "UNFAITHFUL" }, /il a été écarté/],
])("la synthèse n'est demandée qu'au clic et affiche son origine (%o)", async (origin, notice) => {
  reply([check({})]);
  show();
  const button = await screen.findByRole("button", { name: "Rédiger une synthèse" });
  expect(vi.mocked(read).mock.calls.map(([path]) => path)).toEqual(["/data-quality/report"]);
  vi.mocked(read).mockResolvedValue({ generated_at: "2026-12-13T10:00:00Z", text: "Aucun écart constaté.", ...origin } as never);
  fireEvent.click(button);
  const panel = within(await screen.findByRole("region", { name: "Synthèse" }));
  expect(await panel.findByText("Aucun écart constaté.")).toBeTruthy();
  expect(panel.getByText(notice)).toBeTruthy();
});
