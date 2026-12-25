import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, read } from "../api/client";
import { PredictiveReadinessPanel } from "./PredictiveReadinessPanel";

const chief = [{ role_code: "WORKSHOP_CHIEF", scope_type: "SITE", site_id: "s1" }];
let grants = chief;
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ siteId: "s1" }) }));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

const diagnosis = {
  status: "PREDICTIVE_NOT_QUALIFIED_DATA_ABSENT",
  status_label: "prédictif NON QUALIFIÉ — données représentatives absentes",
  model_available: false,
  cutoff: "2026-12-25T07:00:00Z",
  reported_failures: 4,
  labelled_failures: 2,
  vehicles_in_scope: 3,
  thresholds_qualification: "valeur de travail NON QUALIFIÉE",
  by_symptom: [{ symptom_code: "ENGINE", reported: 4, labelled: 2, vehicles_with_labels: 1 }],
  criteria: [
    { code: "HISTORY_DEPTH", label: "Profondeur d'historique", value: "400.00", threshold: "365", unit: "jours", met: true, missing_data: false, reason: "400 jours observés" },
    { code: "METER_REGULARITY", label: "Suivi horamètre", value: "0.333", threshold: "0.8", unit: "part (0 à 1)", met: false, missing_data: false, reason: "1 engins réguliers sur 3" },
    { code: "PROVENANCE", label: "Réel ou fictif", value: null, threshold: null, unit: "—", met: false, missing_data: true, reason: "indiscernables" },
  ],
  prerequisites: [{ code: "BASELINE", status: "ABSENT", detail: "comparaison à une référence" }],
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><PredictiveReadinessPanel /></QueryClientProvider>);
}
const openPanel = () => fireEvent.click(screen.getByRole("button", { name: "Afficher le diagnostic des données" }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = chief;
});

it("annonce l'absence de prédiction et ne charge rien avant l'ouverture", () => {
  show();
  expect(screen.getByText(/Aucune prédiction n'est produite.*toute décision de maintenance reste humaine/)).toBeTruthy();
  expect(read).not.toHaveBeenCalled();
});

it("affiche chaque critère mesuré contre son seuil, avec sa raison", async () => {
  vi.mocked(read).mockResolvedValue(diagnosis as never);
  show();
  openPanel();
  expect(await screen.findByText(/données représentatives absentes/)).toBeTruthy();
  expect(read).toHaveBeenCalledWith("/maintenance/predictive-readiness", { query: { site_id: "s1" } });
  const cells = (name: RegExp) => within(screen.getByRole("row", { name })).getAllByRole("cell").map((c) => c.textContent?.replace(/\s/g, " "));
  expect(cells(/Profondeur/)).toEqual(["Profondeur d'historique", "400 jours", "365 jours", "Atteint", "400 jours observés"]);
  expect(cells(/horamètre/)).toEqual(["Suivi horamètre", "33,3 %", "80 %", "Non atteint", "1 engins réguliers sur 3"]);
  expect(cells(/fictif/)).toEqual(["Réel ou fictif", "—", "—", "Données absentes", "indiscernables"]);
  expect(screen.getByText(/Moteur : 4 signalée/)).toBeTruthy();
  expect(screen.getByText("comparaison à une référence")).toBeTruthy();
});

it("montre le chargement puis le périmètre vide", async () => {
  let resolve: (value: unknown) => void = () => undefined;
  vi.mocked(read).mockReturnValue(new Promise((done) => { resolve = done; }) as never);
  show();
  openPanel();
  expect(screen.getByRole("status").getAttribute("aria-busy")).toBe("true");
  resolve({ ...diagnosis, vehicles_in_scope: 0, reported_failures: 0 });
  expect(await screen.findByText(/aucun engin ni aucune panne dans ce périmètre/)).toBeTruthy();
});

it("signale une erreur et un refus du serveur", async () => {
  vi.mocked(read).mockRejectedValue(new Error("panne réseau"));
  show();
  openPanel();
  expect((await screen.findByRole("alert")).textContent).toContain("Erreur inattendue.");
  cleanup();
  vi.mocked(read).mockRejectedValue(new ApiError(403, { code: "PERMISSION_DENIED", message_fr: "refus", details: null, request_id: null }));
  show();
  openPanel();
  expect((await screen.findByRole("alert")).textContent).toContain("Vous n'avez pas accès à cette information.");
});

it("n'affiche rien sans la permission de lecture", () => {
  grants = [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "s1" }];
  show();
  expect(screen.queryByText(/maintenance prédictive/)).toBeNull();
  expect(read).not.toHaveBeenCalled();
});
