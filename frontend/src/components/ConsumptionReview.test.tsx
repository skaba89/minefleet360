import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { ConsumptionReview } from "./ConsumptionReview";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const gap = (extra: Partial<Schemas["ConsumptionGapOut"]> = {}): Schemas["ConsumptionGapOut"] => ({
  fuel_issue_id: "f1", vehicle_id: "v1", vehicle_fleet_number: "CAM-1", site_id: "s1", fuel_type: "DIESEL", meter_kind: "HOUR_METER",
  interval_start_at: "2026-12-01T08:00:00Z", interval_end_at: "2026-12-03T08:00:00Z", start_meter_value: "400", end_meter_value: "420",
  meter_delta: "20", fuel_liters: "400", rate_liters_per_unit: "20.000", comparison_median_rate: "10.000", comparison_interval_count: 4,
  is_anomaly: true, excess_liters: "200.000", excess_percent: "100.0", usual_meter_delta: "100", fill_count: 2, unmetered_fill_count: 1,
  consecutive_count: 2, checks: ["UNMETERED_FILL", "SHORT_INTERVAL", "REPEATED"], ...extra,
});
const reply = (items: Schemas["ConsumptionGapOut"][], counts: number[], total = items.length) =>
  vi.mocked(read).mockResolvedValue({
    items, total, page: 1, page_size: 10, period_start_at: "2026-11-13T00:00:00Z", period_end_at: "2026-12-13T00:00:00Z",
    vehicles_assessed: counts[0], vehicles_insufficient_history: counts[1], vehicles_without_interval: counts[2],
  } as never);
const query = () => (vi.mocked(read).mock.lastCall![1] as { query: Record<string, unknown> }).query;
const onOpen = vi.fn();

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><ConsumptionReview siteId={null} timezoneOf={() => "Africa/Conakry"} onOpen={onOpen} /></QueryClientProvider>);
}
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("explique un écart avec ses chiffres, et ouvre l'historique de l'engin", async () => {
  reply([gap()], [3, 1, 2]);
  show();
  const row = (await screen.findByText("CAM-1")).closest("tr")!.textContent!;
  expect(row).toContain("20 L/h (+100 %)");
  expect(row).toContain("Référence 10 L/h sur 4 périodes");
  expect(row).toContain("200 Lsur 400 L servis");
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
