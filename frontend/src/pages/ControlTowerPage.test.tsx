import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { ApiError, read } from "../api/client";
import type { Signal, SourceCoverage } from "../lib/controlTower";
import { ControlTowerPage } from "./ControlTowerPage";

let grants: { role_code: string; scope_type: string; site_id: string | null }[] = [];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: null, sites: [{ site_id: "s1", code: "FOSSE" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const signal = (extra: Partial<Signal>): Signal => ({
  source: "GPS_ALERT", signal_id: "g1", category: "GEOLOCATION", nature: "TECHNICAL_ANOMALY", code: "OVERSPEED",
  reference: null, severity: null, state: "NEW", source_state: "ONGOING", site_id: "s1", vehicle_id: "v1",
  vehicle_fleet_number: "CAM-1", immobilizing: null, responsible: { status: "UNTRACKED", user_id: null, display_name: null },
  occurred_at: "2026-12-12T08:00:00Z", due_at: null, overdue: false, reminder: null, provenance: null, link: "/flotte-gps/alertes", ...extra,
});
const source = (extra: Partial<SourceCoverage>): SourceCoverage => ({
  source: "GPS_ALERT", category: "GEOLOCATION", nature: "TECHNICAL_ANOMALY", status: "AVAILABLE", covered_site_ids: null, ...extra,
});
const reply = (items: Signal[], sources: SourceCoverage[] = [source({})], total = items.length) =>
  vi.mocked(read).mockResolvedValue({ items, sources, total, page: 1, page_size: 25, generated_at: "2026-12-13T10:00:00Z" } as never);
const lastQuery = () => (vi.mocked(read).mock.lastCall![1] as { query: Record<string, unknown> }).query;

function show(url = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={[url]}><ControlTowerPage /></MemoryRouter></QueryClientProvider>);
}

beforeEach(() => {
  grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  vi.mocked(read).mockReset();
});
afterEach(cleanup);

it("affiche chaque signal avec ses valeurs d'origine et renvoie au module pour le traitement", async () => {
  reply([
    signal({}),
    signal({
      source: "WORK_ORDER", signal_id: "o1", category: "MAINTENANCE", nature: "DECLARED_INCIDENT", code: "BRAKES", reference: "OT-000012",
      severity: "HIGH", state: "IN_PROGRESS", source_state: "AWAITING_PARTS", immobilizing: true, link: "/atelier/o1",
      responsible: { status: "ASSIGNED", user_id: "u2", display_name: "Mécanicien Fictif" },
    }),
    signal({
      source: "WHEEL_REVIEW", signal_id: "m1:LOW_PRESSURE", category: "WHEEL", code: "LOW_PRESSURE", vehicle_id: null, vehicle_fleet_number: null,
      provenance: "PHYSICAL", source_state: "UNREVIEWED", link: "/iot", responsible: { status: "ASSIGNED", user_id: "u1", display_name: null },
    }),
  ]);
  show();
  const cards = within(await screen.findByRole("list", { name: "Signaux ouverts" })).getAllByRole("listitem");
  expect(cards).toHaveLength(3);
  const [gps, order, wheel] = cards.map((c) => within(c));
  expect(gps!.getByText("Anomalie technique")).toBeTruthy();
  expect(gps!.getByText("Criticité non attribuée")).toBeTruthy();
  expect(gps!.getByText("Non précisée par la source")).toBeTruthy();
  expect(gps!.getByText("Non suivi par la source")).toBeTruthy();
  expect(gps!.getByRole("link").getAttribute("href")).toBe("/flotte-gps/alertes");
  expect(order!.getByText("Panne : Freinage")).toBeTruthy();
  expect(order!.getByText("Incident déclaré")).toBeTruthy();
  expect(order!.getByText("Criticité : Haute")).toBeTruthy();
  expect(order!.getByText("(En attente de pièces)")).toBeTruthy();
  expect(order!.getByText("Immobilisant")).toBeTruthy();
  expect(order!.getByText("Mécanicien Fictif")).toBeTruthy();
  expect(order!.getByRole("link").getAttribute("href")).toBe("/atelier/o1");
  expect(wheel!.getByText("Non rattaché")).toBeTruthy();
  expect(wheel!.getByText("Mesure physique")).toBeTruthy();
  expect(wheel!.getByText("Vous")).toBeTruthy();
  expect(screen.getByText("Toutes les sources sont consultées sur votre périmètre.")).toBeTruthy();
  // Pas de second circuit de traitement.
  expect(screen.queryByRole("button", { name: /prendre en compte|affecter|clôturer/i })).toBeNull();
});

it("nomme les échéances, pneus, documents, actions HSE et positions refusées", async () => {
  reply([
    signal({ source: "MAINTENANCE_DUE", signal_id: "d1", category: "MAINTENANCE", nature: "DEADLINE", code: "HOURS", source_state: "DUE", link: "/maintenance" }),
    signal({ source: "TYRE_ALERT", signal_id: "t1:TREAD_LOW", category: "MAINTENANCE", nature: "STATISTICAL_OBSERVATION", code: "TREAD_LOW", state: "UNTRACKED", source_state: "MOUNTED", link: "/pneus/t1" }),
    signal({ source: "VEHICLE_DOCUMENT", signal_id: "v1", category: "DOCUMENT", nature: "DEADLINE", code: "INSURANCE", state: "UNTRACKED", source_state: "EXPIRED", link: "/vehicules/v1" }),
    signal({ source: "HSE_ACTION", signal_id: "a1", category: "HSE", nature: "DEADLINE", code: "ACTION_OVERDUE", state: "UNTRACKED", source_state: "OPEN", link: "/hse/i1" }),
    signal({ source: "GPS_QUARANTINE", signal_id: "v1:T", code: "FUTURE_TIMESTAMP", source_state: "PENDING", link: "/vehicules/v1" }),
  ]);
  show();
  const cards = within(await screen.findByRole("list", { name: "Signaux ouverts" })).getAllByRole("listitem");
  expect(cards.map((c) => within(c).getByRole("heading").textContent)).toEqual([
    "Entretien à échéance : heures moteur",
    "Pneu : Sculpture proche de la limite",
    "Document échu : Assurance",
    "Action corrective en retard",
    "Positions refusées : horloge du traceur en avance",
  ]);
  expect(within(cards[2]!).getByText("(Échu, non renouvelé)")).toBeTruthy();
  expect(within(cards[1]!).getByRole("link").textContent).toBe("Ouvrir la fiche du pneu");
});

it("nomme les titres de conducteurs échus et les inspections sans suite", async () => {
  const driver = { category: "DRIVER", nature: "DEADLINE", state: "UNTRACKED", source_state: "EXPIRED", vehicle_id: null, vehicle_fleet_number: null, reference: "MAT-0007", due_at: "2026-12-11T00:00:00Z", link: "/conducteurs/d1" } as const;
  reply([
    signal({ ...driver, source: "DRIVER_LICENSE", signal_id: "l1", code: "C" }),
    signal({ ...driver, source: "DRIVER_QUALIFICATION", signal_id: "q1", code: "DRIVING_AUTHORIZATION" }),
    signal({ source: "HSE_INSPECTION", signal_id: "i1", category: "HSE", nature: "DECLARED_STATUS", code: "INSPECTION_FAILED", reference: "INS-000003", source_state: "FAIL", link: "/hse/inspections/i1", responsible: { status: "UNASSIGNED", user_id: null, display_name: null } }),
  ]);
  show();
  const cards = within(await screen.findByRole("list", { name: "Signaux ouverts" })).getAllByRole("listitem");
  expect(cards.map((c) => within(c).getByRole("heading").textContent)).toEqual([
    "Permis échu : catégorie C",
    "Habilitation échue : Habilitation de conduite",
    "Inspection non conforme (critique), sans suite enregistrée",
  ]);
  expect(cards[0]!.textContent).toContain("MAT-0007");
  expect(cards[0]!.textContent).toContain("Échéance (site)10/12/2026É");
  expect(within(cards[1]!).getByRole("link").getAttribute("href")).toBe("/conducteurs/d1");
  expect(within(cards[2]!).getByText("(Non conforme (critique))")).toBeTruthy();
  expect(within(cards[2]!).getByText("Aucun responsable désigné")).toBeTruthy();
});

it("montre l'échéance du module et filtre les retards", async () => {
  reply([
    signal({ source: "WORK_ORDER", signal_id: "o1", category: "MAINTENANCE", nature: "DECLARED_INCIDENT", code: "BRAKES", due_at: "2026-12-12T16:30:00Z", overdue: true }),
    signal({ source: "HSE_ACTION", signal_id: "a1", category: "HSE", nature: "DEADLINE", code: "ACTION_OVERDUE", due_at: "2026-12-11T00:00:00Z", overdue: true }),
    signal({}),
  ]);
  show("/tour-de-controle?responsable=moi");
  const cards = within(await screen.findByRole("list", { name: "Signaux ouverts" })).getAllByRole("listitem").map((c) => c.textContent);
  expect(lastQuery()).toMatchObject({ responsible_user_id: "u1" });
  expect(cards[0]).toContain("En retard");
  expect(cards[0]).toContain("Échéance (site)12/12/2026 16:30");
  expect(cards[1]).toContain("Échéance (site)10/12/2026É"); // échue le 11 à 0 h : date limite du 10
  expect(cards[2]).toContain("Aucune date enregistrée");
  expect(cards[2]).not.toContain("En retard");
  fireEvent.click(screen.getByLabelText("En retard sur une échéance enregistrée"));
  await waitFor(() => expect(lastQuery()).toMatchObject({ overdue_only: true, page: 1 }));
});

it("annonce les sources non lues au lieu de laisser croire à zéro signal", async () => {
  reply([], [
    source({ status: "NO_DATA" }),
    source({ source: "HSE_INCIDENT", category: "HSE", nature: "DECLARED_INCIDENT", status: "NOT_AUTHORIZED" }),
    source({ source: "WORK_ORDER", category: "MAINTENANCE", nature: "DECLARED_INCIDENT", status: "PARTIAL", covered_site_ids: ["s1"] }),
  ]);
  show();
  const gaps = within(await screen.findByRole("note", { name: "Sources incomplètes" }));
  expect(gaps.getByText(/Alertes GPS et zones : indisponible, aucune mesure reçue/)).toBeTruthy();
  expect(gaps.getByText(/Incidents HSE : non consultée, votre rôle n'y a pas accès/)).toBeTruthy();
  expect(gaps.getByText(/Pannes \(ordres de travail\) : consultée seulement sur FOSSE/)).toBeTruthy();
  expect(screen.getByRole("status").textContent).toBe("Aucun signal ouvert avec cette sélection dans les sources consultées (Pannes (ordres de travail)).");
  fireEvent.change(screen.getByLabelText("Catégorie"), { target: { value: "HSE" } });
  expect(await screen.findByText(/Aucune source consultable avec cette sélection/)).toBeTruthy();
});

it("transmet les filtres, bornes de jour incluses, et revient à la première page", async () => {
  reply([signal({})], [source({})], 60);
  show();
  fireEvent.click(await screen.findByRole("button", { name: "Suivant" }));
  await waitFor(() => expect(lastQuery().page).toBe(2));
  fireEvent.change(screen.getByLabelText("Criticité"), { target: { value: "NONE" } });
  await waitFor(() => expect(lastQuery()).toMatchObject({ severity: "NONE", page: 1 }));
  fireEvent.change(screen.getByLabelText("État"), { target: { value: "NEW" } });
  fireEvent.change(screen.getByLabelText("Nature"), { target: { value: "TECHNICAL_ANOMALY" } });
  fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-12-01" } });
  fireEvent.change(screen.getByLabelText("Au (inclus)"), { target: { value: "2026-12-31" } });
  fireEvent.click(screen.getByLabelText("Dont je suis responsable"));
  fireEvent.change(screen.getByLabelText("Engin (n° de parc)"), { target: { value: " cam " } });
  fireEvent.click(screen.getByRole("button", { name: "Filtrer" }));
  await waitFor(() =>
    expect(lastQuery()).toMatchObject({
      state: "NEW", nature: "TECHNICAL_ANOMALY", responsible_user_id: "u1", fleet_number: "cam",
      occurred_from: "2026-12-01T00:00:00.000Z", occurred_to: "2027-01-01T00:00:00.000Z",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Effacer les filtres" }));
  await waitFor(() => expect(lastQuery()).toMatchObject({ severity: undefined, fleet_number: undefined, page: 1 }));
});

it("ouvre les rappels depuis l'accueil et distingue rappel et escalade", async () => {
  reply([signal({ reminder: "REMINDER" }), signal({ signal_id: "g2", reminder: "ESCALATED" }), signal({ signal_id: "g3" })]);
  show("/tour-de-controle?rappels=moi");
  const cards = within(await screen.findByRole("list", { name: "Signaux ouverts" })).getAllByRole("listitem").map((c) => c.textContent);
  expect(lastQuery()).toMatchObject({ reminders_only: true });
  expect(cards[0]).toContain("Rappel : pas encore traité");
  expect(cards[1]).toContain("Escalade : toujours pas traité");
  expect(cards[2]).not.toMatch(/Rappel|Escalade/);
  fireEvent.click(screen.getByLabelText("Rappels qui me concernent"));
  await waitFor(() => expect(lastQuery().reminders_only).toBeUndefined());
});

it("refuse une période inversée sans interroger le serveur", async () => {
  reply([]);
  show();
  fireEvent.change(screen.getByLabelText("Du"), { target: { value: "2026-12-10" } });
  await waitFor(() => expect(read).toHaveBeenCalled());
  const calls = vi.mocked(read).mock.calls.length;
  fireEvent.change(screen.getByLabelText("Au (inclus)"), { target: { value: "2026-12-01" } });
  expect(await screen.findByText("La date de fin précède la date de début.")).toBeTruthy();
  expect(vi.mocked(read).mock.calls.length).toBe(calls);
});

it("affiche le chargement puis l'erreur, jamais un total à zéro", async () => {
  vi.mocked(read).mockRejectedValue(new ApiError(500, { code: "INTERNAL_ERROR", message_fr: "Erreur interne.", details: null, request_id: null }));
  show();
  expect(screen.getByRole("status").textContent).toContain("Chargement");
  expect((await screen.findByRole("alert")).textContent).toContain("Erreur interne.");
  expect(screen.queryByText(/Aucun signal ouvert/)).toBeNull();
  expect(screen.queryByText(/élément/)).toBeNull();
});

it("refuse la page à un rôle sans aucune source, sans appel", () => {
  grants = [{ role_code: "DRIVER", scope_type: "SITE", site_id: "s1" }];
  show();
  expect(screen.getByRole("alert").textContent).toContain("Vous n'avez pas accès à cette page.");
  expect(read).not.toHaveBeenCalled();
});
