import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, read } from "../api/client";
import { measureAge, type SiteSource } from "../lib/controlTower";
import { SitesOverview } from "./SitesOverview";

const setSiteId = vi.fn();
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: null, setSiteId, sites: [{ site_id: "s1", code: "FOSSE" }, { site_id: "s2", code: "PORT" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const source = (code: SiteSource["source"], category: SiteSource["category"], extra: Partial<SiteSource> = {}): SiteSource => ({
  source: code, category, status: "AVAILABLE", open: 0, new: 0, critical: null, oldest_open_at: null, last_measured_at: null, ...extra,
});
const unread = { status: "NOT_AUTHORIZED", open: null, new: null } as const;
const silent = { status: "NO_DATA", open: null, new: null } as const;

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><SitesOverview /></QueryClientProvider>);
}
const cells = (name: string) =>
  within(screen.getByRole("rowheader", { name }).closest("tr")!).getAllByRole("cell").map((c) => c.textContent);

beforeEach(() => {
  setSiteId.mockReset();
  vi.mocked(read).mockReset();
});
afterEach(cleanup);

it("distingue zéro, non consulté, aucune mesure et total partiel", async () => {
  vi.mocked(read).mockResolvedValue({
    page: 1, page_size: 25, total: 2, generated_at: "2026-12-13T10:00:00Z",
    items: [
      { site_id: "s1", site_status: "ACTIVE", sources: [
        source("GPS_ALERT", "GEOLOCATION", { open: 3, last_measured_at: "2026-12-13T07:30:00Z" }),
        source("WHEEL_REVIEW", "WHEEL", silent),
        source("FUEL_PUMP_ANOMALY", "FUEL", unread),
        source("FUEL_STOCK_ALERT", "FUEL", { open: 2 }),
        source("WORK_ORDER", "MAINTENANCE", { open: 4, critical: 1 }),
        source("VEHICLE_IMMOBILIZED", "MAINTENANCE", { open: 1 }),
        source("HSE_INCIDENT", "HSE", { open: 0, critical: 0 }),
        source("VEHICLE_DOCUMENT", "DOCUMENT", { open: 6 }),
        source("DRIVER_LICENSE", "DRIVER", unread), source("DRIVER_QUALIFICATION", "DRIVER", { open: 7 }),
        source("DATA_QUALITY_ANOMALY", "DATA_QUALITY", { open: 2 }),
      ] },
      { site_id: "s2", site_status: "INACTIVE", sources: [
        source("GPS_ALERT", "GEOLOCATION", unread), source("WHEEL_REVIEW", "WHEEL", unread),
        source("FUEL_PUMP_ANOMALY", "FUEL", unread), source("FUEL_STOCK_ALERT", "FUEL", unread),
        source("WORK_ORDER", "MAINTENANCE", unread), source("VEHICLE_IMMOBILIZED", "MAINTENANCE", { open: 5 }),
        source("HSE_INCIDENT", "HSE", unread), source("VEHICLE_DOCUMENT", "DOCUMENT", unread),
        source("DRIVER_LICENSE", "DRIVER", unread), source("DATA_QUALITY_ANOMALY", "DATA_QUALITY", unread),
      ] },
    ],
  } as never);
  show();
  await screen.findByRole("rowheader", { name: "FOSSE" });
  expect(cells("FOSSE").slice(0, 9)).toEqual(["3", "Aucune mesure", "2 (partiel)", "5", "0", "6", "7 (partiel)", "2", "1"]);
  expect(cells("FOSSE")[9]).toContain("Il y a 2 h");
  expect(cells("FOSSE")[10]).toBe("Aucune mesure");
  expect(cells("PORT Site désactivé").slice(0, 11)).toEqual([
    "Non consulté", "Non consulté", "Non consulté", "5 (partiel)", "Non consulté", "Non consulté", "Non consulté", "Non consulté", "Non consulté", "Non consulté", "Non consulté",
  ]);
  fireEvent.click(screen.getByRole("button", { name: "Voir les signaux de PORT" }));
  expect(setSiteId).toHaveBeenCalledWith("s2");
});

it("affiche l'erreur, jamais un tableau vide rassurant", async () => {
  vi.mocked(read).mockRejectedValue(new ApiError(500, { code: "INTERNAL_ERROR", message_fr: "Erreur interne.", details: null, request_id: null }));
  show();
  expect((await screen.findByRole("alert")).textContent).toContain("Erreur interne.");
  expect(screen.queryByRole("table")).toBeNull();
});

it("exprime l'âge d'une mesure sans l'arrondir au-dessus", () => {
  const now = "2026-12-13T10:00:00Z";
  expect(measureAge("2026-12-13T09:59:30Z", now)).toBe("Il y a moins d'une minute");
  expect(measureAge("2026-12-13T09:01:00Z", now)).toBe("Il y a 59 min");
  expect(measureAge("2026-12-11T10:01:00Z", now)).toBe("Il y a 47 h");
  expect(measureAge("2026-12-11T10:00:00Z", now)).toBe("Il y a 2 jours");
  expect(measureAge("2026-12-13T10:05:00Z", now)).toBe("Horodatée dans le futur");
});
