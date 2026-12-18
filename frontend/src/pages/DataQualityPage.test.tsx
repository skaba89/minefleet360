import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, binaryRequest, call, read } from "../api/client";
import type { QualityCheck, QualityReport } from "../lib/dataQuality";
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

const check = (extra: Partial<QualityCheck>): QualityCheck => ({
  code: "VEHICLE_WITHOUT_RATED_PAYLOAD", domain: "FLEET", period_bound: false, examined: 10, to_review: 0,
  status: "CLEAR", examples: [], parameters: [], ...extra,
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
  vi.mocked(call).mockReset();
  vi.mocked(binaryRequest).mockReset();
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

// --- Historique (FINAL99 P7, lots 08-09) -----------------------------------------------------------------

const row = (extra: Record<string, unknown>) => ({
  run_id: "r1", site_id: null, period_days: 30, period_start: "2026-11-13T10:00:00Z", executed_at: "2026-12-13T10:00:00Z",
  outcome: "COMPLETE", code: "VEHICLE_WITHOUT_RATED_PAYLOAD", version: 1, domain: "FLEET", period_bound: false,
  data_source: "vehicle", state: "CONFORME", examined: 10, anomalies: 0, error_code: null, masked: false, ...extra,
});
const side = (last: ReturnType<typeof row> | null, runs = 1) => ({ runs, states: {}, last });

function historyReplies() {
  vi.mocked(read).mockImplementation(async (path: string) => {
    if (path === "/data-quality/report") {
      return { checks: [check({})], not_authorized: [], period_days: 30, generated_at: "2026-12-13T10:00:00Z", period_start: "2026-11-13T10:00:00Z" } as never;
    }
    if (path === "/data-quality/history") {
      return {
        page: 1, page_size: 20, total: 3,
        items: [
          row({ run_id: "r2", state: "DONNEES_INSUFFISANTES", examined: 0, anomalies: 0 }),
          row({ run_id: "r2", code: "WEIGHING_ENTERED_MANUALLY", domain: "DISPATCH", state: "NON_AUTORISE", examined: null, anomalies: null, masked: true }),
          row({ run_id: "r1", site_id: "s1", state: "NON_CONFORME", examined: 10, anomalies: 3 }),
        ],
      } as never;
    }
    if (path === "/data-quality/history/compare") {
      return {
        site_id: null, a: { start: "2026-10-14T10:00:00Z", end: "2026-11-13T10:00:00Z" }, b: { start: "2026-11-13T10:00:00Z", end: "2026-12-13T10:00:00Z" },
        items: [
          { code: "VEHICLE_WITHOUT_RATED_PAYLOAD", masked: false, a: side(row({ state: "NON_CONFORME", anomalies: 3 })), b: side(row({})), anomalies_change: -3 },
          { code: "GPS_CLOCK_SUSPECT", masked: false, a: side(null, 0), b: side(row({ code: "GPS_CLOCK_SUSPECT", state: "DONNEES_INSUFFISANTES", examined: 0, anomalies: 0 })), anomalies_change: null },
          { code: "WEIGHING_ENTERED_MANUALLY", masked: true, a: side(null, 0), b: side(null, 0), anomalies_change: null },
        ],
      } as never;
    }
    if (path === "/data-quality/history/trend") {
      return {
        site_id: null, start: "2026-09-14T10:00:00Z", end: "2026-12-13T10:00:00Z", max_points: 60,
        items: [
          { code: "VEHICLE_WITHOUT_RATED_PAYLOAD", masked: false, points: [], measured_points: 4, direction: "BAISSE" },
          { code: "GPS_CLOCK_SUSPECT", masked: false, points: [], measured_points: 0, direction: "INDETERMINE" },
        ],
      } as never;
    }
    throw new Error(path);
  });
}

async function openHistory() {
  fireEvent.click(await screen.findByRole("button", { name: "Voir l'historique" }));
  return within(await screen.findByRole("region", { name: "Historique" }));
}

it("l'historique n'est lu qu'à la demande et n'affiche jamais « conforme » sans donnée", async () => {
  historyReplies();
  show();
  const history = await openHistory();
  await history.findByText("Mesures enregistrées");
  await waitFor(() => expect(vi.mocked(read).mock.calls.map(([path]) => path)).toEqual(expect.arrayContaining([
    "/data-quality/history", "/data-quality/history/compare", "/data-quality/history/trend",
  ])));
  const [compareTable, historyTable] = history.getAllByRole("table") as [HTMLElement, HTMLElement];
  const table = within(historyTable);
  const rows = table.getAllByRole("row") as [HTMLElement, HTMLElement, HTMLElement, HTMLElement];
  expect(within(rows[1]).getByText("Données insuffisantes")).toBeTruthy();
  expect(within(rows[1]).queryByText("Conforme")).toBeNull();
  expect(within(rows[2]).getByText("Masqué : droit du module absent")).toBeTruthy();
  expect(within(rows[3]).getByText("FOSSE")).toBeTruthy();
  expect(within(rows[3]).getByText("Non conforme")).toBeTruthy();
  const compare = within(compareTable);
  const payload = within(compare.getByRole("row", { name: /Engins sans charge utile/ }));
  expect(payload.getByText("Non conforme — 3 sur 10")).toBeTruthy();
  expect(payload.getByText("Conforme — 0 sur 10")).toBeTruthy();
  expect(payload.getByText("−3")).toBeTruthy();
  expect(payload.getByText("Moins d'anomalies (4 mesures)")).toBeTruthy();
  const gps = within(compare.getByRole("row", { name: /horloge GPS/ }));
  expect(gps.getByText("Aucune mesure")).toBeTruthy();
  expect(gps.getByText("Données insuffisantes")).toBeTruthy();
  expect(gps.getByText("Non calculable")).toBeTruthy();
  expect(gps.getByText("Pas assez de mesures (0 mesure)")).toBeTruthy();
  expect(within(compare.getByRole("row", { name: /Pesées/ })).getAllByText("Non autorisé")).toHaveLength(2);
  expect(screen.queryByText(/score|%|\/100/i)).toBeNull();
});

it("filtre l'historique par contrôle", async () => {
  historyReplies();
  show();
  const history = await openHistory();
  fireEvent.change(await history.findByLabelText("Contrôle"), { target: { value: "GPS_CLOCK_SUSPECT" } });
  await waitFor(() => expect(read).toHaveBeenCalledWith("/data-quality/history", {
    query: { site_id: null, check_code: "GPS_CLOCK_SUSPECT", page: 1, page_size: 20 },
  }));
});

it("enregistre une mesure avec une clé réutilisée après une coupure réseau", async () => {
  historyReplies();
  const network = new ApiError(0, { code: "NETWORK_ERROR", message_fr: "Connexion au serveur impossible.", request_id: null } as never);
  vi.mocked(call).mockRejectedValueOnce(network).mockResolvedValueOnce({
    data: { period_end: "2026-12-13T10:00:00Z", outcome: "PARTIAL" }, etag: null,
  } as never);
  show();
  const history = await openHistory();
  const button = history.getByRole("button", { name: "Enregistrer une mesure (société entière, 30 jours)" });
  fireEvent.click(button);
  expect(await history.findByRole("alert")).toBeTruthy();
  fireEvent.click(button);
  expect((await history.findByRole("status")).textContent).toContain("mesure partielle");
  const [first, second] = vi.mocked(call).mock.calls as unknown as [unknown[], unknown[]];
  expect(first[1]).toBe("/data-quality/runs");
  expect(first[2]).toMatchObject({ body: { site_id: null, period_days: 30 } });
  expect((first[2] as { idempotencyKey: string }).idempotencyKey).toBeTruthy();
  expect((second[2] as { idempotencyKey: string }).idempotencyKey).toBe((first[2] as { idempotencyKey: string }).idempotencyKey);
});

it("un compte de site ne mesure que son site ; l'auditeur exporte sans mesurer", async () => {
  historyReplies();
  grants = [{ role_code: "OPS_MANAGER", scope_type: "SITE", site_id: "s1" }];
  show();
  let history = await openHistory();
  expect(history.queryByRole("button", { name: /Enregistrer une mesure/ })).toBeNull();
  cleanup();
  siteId = "s1";
  show();
  history = await openHistory();
  expect(history.getByRole("button", { name: "Enregistrer une mesure (site FOSSE, 30 jours)" })).toBeTruthy();
  cleanup();
  siteId = null;
  grants = [{ role_code: "AUDITOR", scope_type: "TENANT", site_id: null }];
  show();
  history = await openHistory();
  expect(history.queryByRole("button", { name: /Enregistrer une mesure/ })).toBeNull();
  expect(history.getByRole("button", { name: "Exporter l'historique (CSV)" })).toBeTruthy();
});

it("exporte le CSV filtré et signale une troncature", async () => {
  historyReplies();
  siteId = "s1";
  const createObjectURL = vi.fn(() => "blob:csv");
  Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() });
  const clicked = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  vi.mocked(binaryRequest).mockResolvedValue(
    new Response("﻿\"Exécution\"\r\n", { headers: { "X-Export-Truncated": "true", "Content-Type": "text/csv" } }),
  );
  show();
  const history = await openHistory();
  fireEvent.change(await history.findByLabelText("Contrôle"), { target: { value: "GPS_CLOCK_SUSPECT" } });
  fireEvent.click(history.getByRole("button", { name: "Exporter l'historique (CSV)" }));
  expect(await history.findByText(/limité aux 5 000 lignes/)).toBeTruthy();
  expect(binaryRequest).toHaveBeenCalledWith("/data-quality/history/export?site_id=s1&check_code=GPS_CLOCK_SUSPECT");
  expect(createObjectURL).toHaveBeenCalledTimes(1);
  expect(clicked).toHaveBeenCalledTimes(1);
  clicked.mockRestore();
});
