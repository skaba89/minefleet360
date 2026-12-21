import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { call } from "../api/client";
import { parseCoordinates, VehicleTrackPanel } from "./GpsHistory";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [
  { role_code: "HSE", scope_type: "TENANT", site_id: null },
];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ timezone: "Africa/Conakry", grants }) }));
let siteTz = "Africa/Conakry";
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ siteId: "s1", sites: [], timezoneOf: () => siteTz }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), call: vi.fn(), read: vi.fn() }));

const track = {
  vehicle_id: "v1", period_start: "2026-11-02T00:00:00Z", period_end: "2026-11-02T06:00:00Z", signal: "LOST",
  last_recorded_at: "2026-11-02T05:00:00Z", truncated: false, distance_km: 2.78, late_points: 1, ignored_points: 2,
  points: [
    { latitude: 9.49, longitude: -13.705, speed_kmh: null, accuracy_m: 10, recorded_at: "2026-11-02T03:00:00Z", received_at: "2026-11-02T03:00:00Z", late: false, source: "TRACKER" },
    { latitude: 9.515, longitude: -13.705, speed_kmh: null, accuracy_m: 10, recorded_at: "2026-11-02T03:32:00Z", received_at: "2026-11-02T03:32:00Z", late: false, source: "TRACKER" },
  ],
  gaps: [{ start: "2026-11-02T03:32:00Z", end: "2026-11-02T04:14:00Z", minutes: 42 }],
  stops: [{ start: "2026-11-02T03:08:00Z", end: "2026-11-02T03:28:00Z", minutes: 20, latitude: 9.505, longitude: -13.705 }],
  geofence_events: [
    { vehicle_id: "v1", vehicle_fleet_number: "CAM-1", site_geofence_id: "g1", geofence_name: "Fosse nord", geofence_kind: "LOADING_AREA", event_type: "ENTER", occurred_at: "2026-11-02T03:06:00Z" },
  ],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><VehicleTrackPanel vehicleId="v1" siteId="s1" /></QueryClientProvider>);
  return client;
}

beforeEach(() => vi.mocked(call).mockResolvedValue({ data: track, etag: null } as never));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "HSE", scope_type: "TENANT", site_id: null }];
  siteTz = "Africa/Conakry";
});

it("exige une finalité puis affiche zones, arrêts, interruptions et tracé", async () => {
  const client = show();
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  expect(call).not.toHaveBeenCalled(); // finalité obligatoire (champ requis)
  fireEvent.change(screen.getByLabelText("Finalité"), { target: { value: "INCIDENT_INVESTIGATION" } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  await waitFor(() => expect(call).toHaveBeenCalledOnce());
  const options = vi.mocked(call).mock.calls[0]![2] as { query: { purpose: string } };
  expect(options.query.purpose).toBe("INCIDENT_INVESTIGATION");
  expect(await screen.findByText(/Entrée : Fosse nord/)).toBeTruthy();
  expect(screen.getByText(/42 min sans position/)).toBeTruthy();
  expect(screen.getByText("Signal perdu")).toBeTruthy();
  expect(screen.getByRole("region", { name: "Relecture du trajet" })).toBeTruthy();
  client.clear();
});

it("P9-15 : signale les arrêts atypiques, l'horloge suspecte et le temps par zone sans rien estimer", async () => {
  vi.mocked(call).mockResolvedValue({
    data: {
      ...track,
      clock_suspect_points: 1,
      stop_classification: "AVAILABLE",
      stops: [
        { ...track.stops[0], geofence_ids: ["g1"], atypical: false, atypical_reasons: [] },
        { start: "2026-11-02T04:20:00Z", end: "2026-11-02T05:30:00Z", minutes: 70, latitude: 9.52, longitude: -13.7, geofence_ids: [], atypical: true, atypical_reasons: ["OUTSIDE_OPERATIONAL_ZONES", "LONG_STOP"] },
      ],
      zone_times: [
        { site_geofence_id: "g1", geofence_name: "Fosse nord", geofence_kind: "LOADING_AREA", visits: 1, measured_minutes: 22, unmeasured_minutes: 40, stopped_minutes: 20, inside_at_window_start: false, inside_at_window_end: true },
      ],
    },
    etag: null,
  } as never);
  const client = show();
  fireEvent.change(screen.getByLabelText("Finalité"), { target: { value: "OPERATIONS_REVIEW" } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  expect(await screen.findByText(/1 position\(s\) à l'horloge suspecte/)).toBeTruthy();
  expect(screen.getAllByText("Arrêt atypique")).toHaveLength(1);
  expect(screen.getByText(/hors de toute zone d'exploitation, 60 min ou plus \(valeur de travail\)/)).toBeTruthy();
  const row = screen.getByRole("row", { name: /Fosse nord/ });
  expect(row.textContent).toMatch(/22 min/);
  expect(row.textContent).toMatch(/20 min/);
  expect(row.textContent).toMatch(/40 min non comptées/);
  expect(row.textContent).toMatch(/durée minorée par la période/);
  client.clear();
});

it("P12-14 : distingue distance GPS et distance routière, signale les arrêts aux bords non mesurés", async () => {
  const client = show();
  fireEvent.change(screen.getByLabelText("Finalité"), { target: { value: "OPERATIONS_REVIEW" } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  expect(await screen.findByText(/Distance mesurée par GPS : 2,78 km/)).toBeTruthy();
  expect(screen.getByText(/somme des distances géodésiques entre positions retenues successives/)).toBeTruthy();
  expect(screen.getByText(/Distance routière : non disponible/)).toBeTruthy();
  expect(screen.getByText(/valeurs de travail, non qualifiées/)).toBeTruthy();
  // Arrêt 03:08 → 03:28 entre deux positions retenues hors bords : aucune mention de durée minorée.
  expect(screen.queryByText(/durée minorée\)/)).toBeNull();
  client.clear();
});

it("P12-14 : arrêt à travers minuit heure du site, début et fin non mesurés signalés", async () => {
  siteTz = "Asia/Kolkata"; // UTC+05:30
  vi.mocked(call).mockResolvedValue({
    data: {
      ...track,
      points: [
        { ...track.points[0], recorded_at: "2026-11-02T18:20:00Z", received_at: "2026-11-02T18:20:00Z" },
        { ...track.points[0], recorded_at: "2026-11-02T18:35:00Z", received_at: "2026-11-02T18:35:00Z" },
        { ...track.points[0], recorded_at: "2026-11-02T18:50:00Z", received_at: "2026-11-02T18:50:00Z" },
        { ...track.points[0], recorded_at: "2026-11-02T19:05:00Z", received_at: "2026-11-02T19:05:00Z", quality: "IMPRECISE" },
      ],
      gaps: [],
      stops: [{ start: "2026-11-02T18:20:00Z", end: "2026-11-02T18:50:00Z", minutes: 30, latitude: 9.49, longitude: -13.705 }],
    },
    etag: null,
  } as never);
  const client = show();
  fireEvent.change(screen.getByLabelText("Finalité"), { target: { value: "SECURITY" } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  const stop = await screen.findByText(/02\/11\/2026 23:50 → 03\/11\/2026 00:20 \(30 min, durée minorée\)/);
  // La position écartée de 19:05 n'est pas la dernière position retenue : la fin reste « non mesurée » à 18:50.
  expect(stop.textContent).toMatch(/début non mesuré/);
  expect(stop.textContent).toMatch(/encore immobile à la dernière position retenue/);
  client.clear();
});

it("P13-07a : signale le début non mesuré d'un arrêt après une coupure GPS sans modifier sa durée", async () => {
  const at = ["03:00", "03:40", "03:50", "04:00", "04:10"].map((time) => `2026-11-02T${time}:00Z`);
  vi.mocked(call).mockResolvedValue({
    data: {
      ...track,
      points: at.map((timestamp, i) => ({
        ...track.points[0],
        recorded_at: timestamp,
        received_at: timestamp,
        latitude: i === 4 ? 9.5 : 9.49,
        quality: "OK",
      })),
      gaps: [{ start: at[0], end: at[1], minutes: 40 }],
      stops: [{ start: at[1], end: at[3], minutes: 20, latitude: 9.49, longitude: -13.705 }],
    },
    etag: null,
  } as never);
  const client = show();
  fireEvent.change(screen.getByLabelText("Finalité"), { target: { value: "OPERATIONS_REVIEW" } });
  fireEvent.click(screen.getByRole("button", { name: "Afficher le trajet" }));
  const stop = await screen.findByText(/20 min, durée minorée\)/);
  expect(stop.textContent).toMatch(/après une interruption de réception : début non mesuré/);
  expect(stop.textContent).not.toMatch(/fin non mesurée/);
  client.clear();
});

it("n'affiche rien sans le droit d'historique", () => {
  grants = [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "s1" }];
  const client = show();
  expect(screen.queryByRole("region", { name: "Historique de trajet" })).toBeNull();
  client.clear();
});

it("convertit les sommets saisis en latitude, longitude vers l'ordre GeoJSON", () => {
  expect(parseCoordinates("9.50, -13.71\n9.50;-13.70\n 9.51 -13.70 \n")).toEqual([[-13.71, 9.5], [-13.7, 9.5], [-13.7, 9.51]]);
  expect(() => parseCoordinates("abc")).toThrow("Ligne invalide");
});
