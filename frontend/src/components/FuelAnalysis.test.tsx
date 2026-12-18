import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { FuelAnalysis } from "./FuelAnalysis";

vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const check = (extra: Partial<Schemas["RobustCheckOut"]> = {}): Schemas["RobustCheckOut"] => ({
  status: "WITHIN_RANGE", value: "700.000", sample_size: 7, minimum_sample_size: 6, median: "700.000", mad: "0.000", score: "0.00", ...extra,
});
const replenishment = (extra: Partial<Schemas["FuelReplenishmentOut"]> = {}): Schemas["FuelReplenishmentOut"] => ({
  status: "NOT_COMPUTED", lead_time_days: 3, safety_stock_liters: "0", incoming_liters: "0", stock_position_liters: null,
  lead_time_demand_liters: null, reorder_point_liters: null, suggested_liters: null, days_until_reorder_point: null, ...extra,
});
const tank = (extra: Partial<Schemas["FuelTankForecastOut"]> = {}): Schemas["FuelTankForecastOut"] => ({
  fuel_tank_id: "t1", site_id: "s1", tank_code: "CUVE-A", fuel_type: "DIESEL", capacity_liters: "20000", available_liters: "500.000",
  status: "AVAILABLE", history_days: 60, minimum_history_days: 42, daily_mean_liters: "100.000", daily_low_liters: "90.000", daily_high_liters: "110.000",
  error_share: "0.10", high_error: false, folds: [{ test_start: "2026-12-11", test_end: "2026-12-17", predicted_liters: "700", actual_liters: "760" }],
  horizon_days: 7, projected_stock_liters: "-200.000", projected_stock_low_liters: "-270.000", projected_stock_high_liters: "-130.000",
  days_of_cover: "5.0", days_of_cover_low: "4.5", days_of_cover_high: "5.6",
  replenishment: replenishment({ status: "REORDER_SUGGESTED", stock_position_liters: "500.000", lead_time_demand_liters: "330.000", reorder_point_liters: "1330.000", suggested_liters: "19800" }),
  ...extra,
});
const analysis: Schemas["FuelAnalysisOut"] = {
  method_version: "fuel-analysis-v1", as_of: "2026-12-18T10:00:00Z",
  parameters: {
    vehicle_minimum_intervals: 6, vehicle_history_intervals: 12, site_minimum_weeks: 6, site_history_weeks: 12, robust_score_threshold: "3.5",
    mad_scale: "1.4826", scale_floor_share: "0.05", forecast_train_days: 28, forecast_test_days: 7, forecast_max_folds: 4, forecast_minimum_folds: 2,
    high_error_share: "0.5", lead_time_days: 3,
  },
  vehicles: [
    { vehicle_id: "v1", vehicle_fleet_number: "CAM-01", site_id: "s1", liters: "2500", fill_count: 1, meter_kind: "HOUR_METER", intervals_in_period: 1, intervals_assessed: 1, deviation_count: 1, latest_interval_end_at: "2026-12-13T10:00:00Z", latest: check({ status: "DEVIATION_HIGH", value: "25.000", median: "10.000", score: "98.00" }) },
    { vehicle_id: "v2", vehicle_fleet_number: "CAM-02", site_id: "s1", liters: "1000", fill_count: 1, meter_kind: "HOUR_METER", intervals_in_period: 1, intervals_assessed: 0, deviation_count: 0, latest_interval_end_at: "2026-12-14T10:00:00Z", latest: check({ status: "INSUFFICIENT_DATA", sample_size: 3, median: null, mad: null, score: null }) },
  ],
  vehicles_total: 2,
  sites: [{ site_id: "s1", site_code: "MINE", site_name: "Site fictif", distributed_liters: "3500", vehicles_with_fills: 2, vehicles_assessed: 1, vehicles_with_deviation: 1, vehicles_insufficient_history: 1, tank_count: 2, available_liters: "500", weekly: check() }],
  tanks: [tank(), tank({ fuel_tank_id: "t2", tank_code: "CUVE-B", status: "INSUFFICIENT_DATA", history_days: 11, daily_mean_liters: null, daily_low_liters: null, daily_high_liters: null, error_share: null, folds: [], days_of_cover: null, days_of_cover_low: null, days_of_cover_high: null, replenishment: replenishment() })],
};

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><FuelAnalysis siteId="s1" enabled /></QueryClientProvider>);
}

it("affiche écarts, données insuffisantes et suggestion explicable sans vocabulaire accusatoire", async () => {
  vi.mocked(read).mockResolvedValue({ analysis } as never);
  show();
  expect(await screen.findByText("Écart haut à vérifier")).toBeTruthy();
  expect(screen.getByText("Données insuffisantes · 3/6")).toBeTruthy();
  expect(screen.getByText("Suggéré : 19 800 L")).toBeTruthy();
  expect(screen.getByText(/Point de commande = stock de sécurité 0 L \+ consommation haute pendant 3 j 330 L = 1 330 L/)).toBeTruthy();
  expect(screen.getByText("Données insuffisantes : 11 j d’historique sur 42 j requis")).toBeTruthy();
  expect(screen.getByText("Non calculé")).toBeTruthy();
  expect(screen.getByText("10 % sur 1 semaine(s) de test")).toBeTruthy();
  expect(document.body.textContent).not.toMatch(/fraude|conducteur/i);
  expect(vi.mocked(read).mock.lastCall![1]).toMatchObject({ query: { site_id: "s1", analysis: true, lead_time_days: 3 } });
});

it("recalcule avec le délai d’approvisionnement saisi", async () => {
  vi.mocked(read).mockResolvedValue({ analysis } as never);
  show();
  await screen.findByText("Écart haut à vérifier");
  fireEvent.change(screen.getByLabelText("Délai d’approvisionnement en jours"), { target: { value: "10" } });
  await waitFor(() => expect(vi.mocked(read).mock.lastCall![1]).toMatchObject({ query: { lead_time_days: 10 } }));
});
