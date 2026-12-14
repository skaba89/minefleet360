import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, expect, it, vi } from "vitest";

import { call, read, type Schemas } from "../api/client";
import { ConsumptionReview } from "./ConsumptionReview";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn(), call: vi.fn() }));

const gap = (extra: Partial<Schemas["ConsumptionGapOut"]> = {}): Schemas["ConsumptionGapOut"] => ({
  fuel_issue_id: "f1", vehicle_id: "v1", vehicle_fleet_number: "CAM-1", site_id: "s1", fuel_type: "DIESEL", meter_kind: "HOUR_METER",
  interval_start_at: "2026-12-01T08:00:00Z", interval_end_at: "2026-12-03T08:00:00Z", start_meter_value: "400", end_meter_value: "420",
  meter_delta: "20", fuel_liters: "400", rate_liters_per_unit: "20.000", comparison_median_rate: "10.000", comparison_interval_count: 4,
  is_anomaly: true, direction: "HIGH", excess_liters: "200.000", excess_percent: "100.0", usual_meter_delta: "100", fill_count: 2, unmetered_fill_count: 1,
  consecutive_count: 2, checks: ["UNMETERED_FILL", "SHORT_INTERVAL", "REPEATED"], review: null, work_order: null, ...extra,
});
const entry: Schemas["ConsumptionReviewEntry"] = {
  fuel_consumption_review_id: "r1", meter_kind: "HOUR_METER", outcome: "MONITOR", comment: "Vérifié au plein suivant", rate: "20", comparison_rate: "10",
  excess_liters: "200", actor_user_id: "u2", actor_name: "Responsable Fictif", reviewed_at: "2026-12-12T09:00:00Z",
};
let history: Schemas["ConsumptionReviewEntry"][] = [];
const reply = (items: Schemas["ConsumptionGapOut"][], counts: number[], total = items.length, done = 0) =>
  vi.mocked(read).mockImplementation((async (path: string) => path.endsWith("/consumption-reviews") ? { items: history, total: history.length } : {
    items, total, reviewed_count: done, page: 1, page_size: 10, period_start_at: "2026-11-13T00:00:00Z", period_end_at: "2026-12-13T00:00:00Z",
    vehicles_assessed: counts[0], vehicles_insufficient_history: counts[1], vehicles_without_interval: counts[2],
  }) as never);
const query = () => (vi.mocked(read).mock.lastCall![1] as { query: Record<string, unknown> }).query;
const onOpen = vi.fn();

function show(manage = true, readable = true, request = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><ConsumptionReview siteId={null} timezoneOf={() => "Africa/Conakry"} onOpen={onOpen} canRead={() => readable} canManage={() => manage} canRequest={() => request} /></MemoryRouter></QueryClientProvider>);
}
afterEach(() => {
  cleanup();
  history = [];
  vi.clearAllMocks();
});

it("explique un écart avec ses chiffres, et ouvre l'historique de l'engin", async () => {
  reply([gap()], [3, 1, 2]);
  show();
  const row = (await screen.findByText("CAM-1")).closest("tr")!.textContent!;
  expect(row).toContain("20 L/h (+100 %)");
  expect(row).toContain("Référence 10 L/h sur 4 périodes");
  expect(row).toContain("+200 Lsur 400 L servis");
  expect(row).toContain("1 ravitaillement(s) sans relevé de compteur sur 2");
  expect(row).toContain("Période courte (20 h, contre 100 h d'habitude)");
  expect(row).toContain("2e période de suite");
  expect(screen.getByText(/pas une\s+preuve de fraude/)).toBeTruthy();
  expect(screen.getByText("3 non évalué(s)")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Voir l'historique de CAM-1" }));
  expect(onOpen).toHaveBeenCalledWith("v1");
});

it("ne confond pas « aucun écart » et « rien n'a pu être évalué »", async () => {
  reply([], [0, 2, 1]);
  show();
  expect(await screen.findByText(/Aucun engin évaluable .* la présence d'écarts est inconnue/)).toBeTruthy();
  cleanup();
  reply([], [4, 0, 0]);
  show();
  expect(await screen.findByText("Aucun écart parmi les engins évalués.")).toBeTruthy();
});

it("revient à la première page quand la période change", async () => {
  reply([gap()], [1, 0, 0], 30);
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Suivant" }));
  await waitFor(() => expect(query()).toMatchObject({ page: 2, days: 30 }));
  fireEvent.change(await screen.findByLabelText("Période"), { target: { value: "90" } });
  await waitFor(() => expect(query()).toMatchObject({ page: 1, days: 90 }));
});

it("classe un écart avec un commentaire obligatoire", async () => {
  vi.mocked(call).mockResolvedValue({} as never);
  reply([gap()], [1, 0, 0]);
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Classer l'écart de CAM-1" }));
  expect(await screen.findByText("Aucune vérification enregistrée.")).toBeTruthy();
  const save = screen.getByRole<HTMLButtonElement>("button", { name: "Enregistrer" });
  fireEvent.change(screen.getByLabelText("Classement"), { target: { value: "DATA_ERROR" } });
  expect(save.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText("Commentaire"), { target: { value: " Compteur mal recopié " } });
  expect(screen.queryByRole("option", { name: /fraude/i })).toBeNull();
  fireEvent.click(save);
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/fuel/issues/{fuel_issue_id}/consumption-reviews", {
    path: { fuel_issue_id: "f1" },
    body: { meter_kind: "HOUR_METER", outcome: "DATA_ERROR", comment: "Compteur mal recopié", current_review_id: null },
  }));
  await waitFor(() => expect(screen.queryByRole("form", { name: "Classer l'écart" })).toBeNull());
});

it("annonce les écarts masqués, et signale une vérification périmée", async () => {
  history = [entry];
  reply([gap({ review: { fuel_consumption_review_id: "r1", outcome: "MONITOR", reviewed_at: entry.reviewed_at, outdated: true } })], [1, 0, 0], 1, 2);
  show(false);
  expect(await screen.findByText(/2 écart\(s\) vérifié\(s\) sans action restante, masqué\(s\)/)).toBeTruthy();
  expect(screen.getByText("À revérifier")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Consulter l'écart de CAM-1" }));
  expect(await screen.findByText("Vérifié au plein suivant")).toBeTruthy();
  expect(screen.getByText(/Le calcul a changé/)).toBeTruthy();
  expect(screen.queryByRole("form")).toBeNull(); // lecture seule
  fireEvent.click(screen.getByLabelText("Afficher aussi les écarts traités"));
  await waitFor(() => expect(vi.mocked(read).mock.calls.some(([, o]) => (o as { query: Record<string, unknown> }).query.include_reviewed === true)).toBe(true));
});

it("n'ouvre pas le suivi à un lecteur des seuls stocks", async () => {
  reply([gap()], [1, 0, 0]);
  show(false, false);
  expect(await screen.findByText("Pas encore vérifié")).toBeTruthy();
  expect(screen.queryByRole("button", { name: /l'écart de CAM-1/ })).toBeNull();
});

const check = { fuel_consumption_review_id: "r1", outcome: "MECHANICAL_CHECK", reviewed_at: "2026-12-12T09:00:00Z", outdated: false } as const;
const ASK = { name: "Demander un contrôle à l'atelier" };

it("transmet un contrôle mécanique à l'atelier, sans immobiliser l'engin", async () => {
  vi.mocked(call).mockResolvedValue({} as never);
  reply([gap({ review: check })], [1, 0, 0]);
  show(true, true, true);
  fireEvent.click(await screen.findByRole("button", { name: "Classer l'écart de CAM-1" }));
  const text = screen.getByLabelText<HTMLTextAreaElement>("Demande à l'atelier").value;
  expect(text).toMatch(/20 L\/h du .* pour une référence de 10 L\/h\. Surplus estimé : 200 L\./);
  expect(text).toContain("cause non établie");
  fireEvent.change(screen.getByLabelText("Organe à contrôler"), { target: { value: "ENGINE" } });
  fireEvent.click(screen.getByRole("button", { name: "Créer l'ordre de travail" }));
  await waitFor(() => expect(call).toHaveBeenCalledWith("post", "/work-orders", {
    body: { vehicle_id: "v1", symptom_code: "ENGINE", priority: "NORMAL", description: text, immobilize: false, fuel_gap: { fuel_issue_id: "f1", meter_kind: "HOUR_METER" } },
  }));
});

it.each([
  ["sans droit de demander", gap({ review: check }), false],
  ["classé autrement", gap({ review: { ...check, outcome: "MONITOR" } }), true],
  ["calcul modifié", gap({ review: { ...check, outdated: true } }), true],
  ["déjà transmis", gap({ review: check, work_order: { linked_at: check.reviewed_at, work_order_id: "o1", number: 12, status: "APPROVED" } }), true],
])("ne propose pas de demande à l'atelier : %s", async (_, item, request) => {
  reply([item], [1, 0, 0]);
  show(true, true, request);
  fireEvent.click(await screen.findByRole("button", { name: "Classer l'écart de CAM-1" }));
  expect(await screen.findByText("Aucune vérification enregistrée.")).toBeTruthy();
  expect(screen.queryByRole("form", ASK)).toBeNull();
});

it("montre où en est l'atelier, et seulement la date à qui ne lit pas les ordres de travail", async () => {
  reply([gap({ review: check, work_order: { linked_at: check.reviewed_at, work_order_id: "o1", number: 12, status: "APPROVED" } })], [1, 0, 0]);
  show();
  expect((await screen.findByRole("link", { name: "OT-000012" })).getAttribute("href")).toBe("/atelier/o1");
  expect(screen.getByText(/approuvé/)).toBeTruthy();
  cleanup();
  reply([gap({ review: check, work_order: { linked_at: check.reviewed_at, work_order_id: null, number: null, status: null } })], [1, 0, 0]);
  show();
  expect(await screen.findByText(/Transmis à l'atelier le/)).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});

it("distingue une consommation trop basse et filtre par sens", async () => {
  reply([gap({ direction: "LOW", excess_liters: "-1500.000", excess_percent: "-60.0", rate_liters_per_unit: "4", meter_delta: "250", checks: ["LONG_INTERVAL", "REPEATED"], review: check })], [1, 0, 0]);
  show(true, true, true);
  const row = (await screen.findByText("CAM-1")).closest("tr")!.textContent!.replace(/\s/g, " ");
  expect(row).toContain("4 L/h (-60 %)");
  expect(row).toContain("-1 500 L");
  expect(row).toContain("Vérifier qu'aucun ravitaillement ne manque");
  expect(row).toContain("Période longue (250 h, contre 100 h d'habitude)");
  expect(row).toContain("2e période de suite en dessous");
  fireEvent.click(screen.getByRole("button", { name: "Classer l'écart de CAM-1" }));
  expect(screen.getByLabelText<HTMLTextAreaElement>("Demande à l'atelier").value.replace(/\s/g, " ")).toContain("Manque estimé : 1 500 L.");
  fireEvent.change(screen.getByLabelText("Consommations"), { target: { value: "LOW" } });
  await waitFor(() => expect(vi.mocked(read).mock.calls.some(([, o]) => (o as { query: Record<string, unknown> }).query.direction === "LOW")).toBe(true));
});
