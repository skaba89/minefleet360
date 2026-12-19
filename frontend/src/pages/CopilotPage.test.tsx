import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { read, type Schemas } from "../api/client";
import { CopilotPage } from "./CopilotPage";

let grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null as string | null }];
vi.mock("../auth/AuthContext", () => ({ useMe: () => ({ workspace_code: "t", user_account_id: "u1", timezone: "Africa/Conakry", grants }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: "s1", sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({ ...(await original<typeof import("../api/client")>()), read: vi.fn() }));

type Answer = Schemas["CopilotAnswer"];
const OFF = { available: false, reason: "DISABLED", text: null, model: null } as const;

const catalog = (ai: Schemas["CopilotAi"] = OFF): Schemas["CopilotCatalog"] => ({
  computed_by: "Réponse calculée par l'application. Aucune IA.",
  ai,
  questions: [
    {
      code: "COSTLIEST_VEHICLES", title: "Quels engins coûtent le plus cher ?", description: "Coût complet par engin.", readable: true,
      parts: [{ title: "Coût complet", permissions: ["cost.vehicle.read"], route: "GET /costs/vehicles" }],
    },
    {
      code: "LOSS_MAKING_CONTRACTS", title: "Quels contrats sont déficitaires ?", description: "Marge par contrat.", readable: false,
      parts: [{ title: "Marge par contrat", permissions: ["finance.revenue.read"], route: "aucune (méthode à valider)" }],
    },
  ],
});

const answer = (extra: Partial<Answer> = {}): Answer => ({
  question: "COSTLIEST_VEHICLES", title: "Quels engins coûtent le plus cher ?", status: "ANSWERED", site_id: "s1",
  sites: [{ site_id: "s1", code: "MINE", name: "Mine fictive" }], period_days: 30,
  period_start: "2026-11-18T10:00:00Z", period_end: "2026-12-18T10:00:00Z", generated_at: "2026-12-18T10:02:00Z",
  computed_by: "Réponse calculée par l'application. Aucune IA.",
  hidden_items: 1, hidden_sections: ["Ordres de travail ouverts"],
  explanation: ["Engin le plus coûteux : DEMO-CAM-001."],
  recommendations: [{ code: "REVIEW", text: "Revoir le coût de l'engin", link: "/couts", basis: "Règle fictive" }],
  limits: ["Limite fictive du copilote"],
  ai: OFF,
  sections: [{
    code: "COST", title: "Coût complet", module: "couts", sources: ["GET /costs/vehicles (cost.vehicle.read)"], limits: ["Limite de section"],
    figures: [
      {
        code: "OPERATING_COST", title: "Coût d'exploitation", module: "couts", status: "OK", value: "1500000", unit: "GNF", digits: 0,
        detail: "Coût connu", definition: "Définition fictive", source: "GET /costs/vehicles → total", period: "PERIOD", link: "/couts",
      },
      {
        code: "MTBF", title: "Temps moyen entre pannes", module: "atelier", status: "NO_DATA", value: null, unit: "h", digits: 1,
        detail: "", definition: "Définition fictive", source: "GET /maintenance/reliability", period: "PERIOD", link: "/atelier/fiabilite",
      },
    ],
    tables: [{
      code: "COSTLIEST_VEHICLES", title: "Engins les plus coûteux", definition: "Ordre du service.", source: "GET /costs/vehicles",
      period: "PERIOD", columns: ["Engin", "Coût"], rows: [["DEMO-CAM-001", "1500000"], ["DEMO-CAM-002", null]], truncated: false, limits: [],
    }],
  }],
  ...extra,
});

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><CopilotPage /></MemoryRouter></QueryClientProvider>);
}

function mockApi(reply: Answer, cat = catalog()) {
  vi.mocked(read).mockImplementation(((path: string) => Promise.resolve(path === "/copilot/questions" ? cat : reply)) as never);
}

beforeEach(() => mockApi(answer()));
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
});

it("propose seulement le registre fermé, sans aucune saisie libre, et dit que l'IA n'est pas activée", async () => {
  show();
  const select = await screen.findByLabelText("Question");
  expect(within(select).getByRole("option", { name: "Quels contrats sont déficitaires ? (non lisible avec vos droits)" })).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  expect(screen.queryByRole("searchbox")).toBeNull();
  expect(screen.getByText("Calcul déterministe — IA non activée")).toBeTruthy();
  expect(screen.queryByLabelText(/reformulation IA/)).toBeNull();
  expect(screen.getByText(/Choisissez une question/)).toBeTruthy();
  expect(vi.mocked(read)).toHaveBeenCalledTimes(1);
});

it("affiche chiffres, tableaux, sources, permissions, fraîcheur, période, parties masquées et liens", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "COSTLIEST_VEHICLES" } });
  await screen.findByRole("heading", { level: 2, name: "Quels engins coûtent le plus cher ?" });
  await screen.findByText("Réponse calculée");
  expect(vi.mocked(read)).toHaveBeenLastCalledWith("/copilot/ask", {
    query: { question: "COSTLIEST_VEHICLES", site_id: "s1", period_days: 30, with_ai: false },
  });
  expect(screen.getByText(/permission exigée : cost.vehicle.read/)).toBeTruthy();
  const row = screen.getByText("Coût d'exploitation").closest("tr")!;
  expect(within(row).getByText(/^1.500.000 GNF$/)).toBeTruthy();
  expect(within(row).getByRole("link", { name: "Ouvrir l'écran" }).getAttribute("href")).toBe("/couts");
  const missing = screen.getByText("Temps moyen entre pannes").closest("tr")!;
  expect(within(missing).getByText("—")).toBeTruthy();
  expect(within(missing).getByText("Données manquantes")).toBeTruthy();
  expect(screen.getByText("DEMO-CAM-001")).toBeTruthy();
  expect(screen.getByText(/GET \/costs\/vehicles \(cost.vehicle.read\)/)).toBeTruthy();
  expect(screen.getByText(/Calculé le/)).toBeTruthy();
  expect(screen.getByText(/30 jours\)/)).toBeTruthy();
  const hidden = screen.getByRole("region", { name: "Parties masquées" });
  expect(within(hidden).getByText("Ordres de travail ouverts")).toBeTruthy();
  expect(within(hidden).getByText("Masquée")).toBeTruthy();
  const screens = screen.getByRole("navigation", { name: "Écrans sources" });
  expect(within(screens).getAllByRole("link").map((a) => a.getAttribute("href"))).toEqual(["/couts", "/atelier/fiabilite"]);
  expect(screen.getByText("Limite fictive du copilote")).toBeTruthy();
  expect(screen.getAllByText(/Calcul déterministe — IA non activée/).length).toBeGreaterThan(1);
});

it("rend honnêtement NOT_AUTHORIZED et METHOD_NOT_VALIDATED, sans chiffre", async () => {
  mockApi(answer({ status: "NOT_AUTHORIZED", sections: [], recommendations: [], hidden_sections: ["Coût complet"], explanation: ["Non autorisé pour ce périmètre."] }));
  show();
  fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "COSTLIEST_VEHICLES" } });
  expect(await screen.findByText("Non autorisé pour ce périmètre")).toBeTruthy();
  expect(screen.queryByRole("table")).toBeNull();
  cleanup();
  mockApi(answer({ question: "LOSS_MAKING_CONTRACTS", title: "Quels contrats sont déficitaires ?", status: "METHOD_NOT_VALIDATED", hidden_sections: [], recommendations: [],
    sections: [{ code: "MARGIN", title: "Marge par contrat", module: "finance", sources: ["aucune (finance.revenue.read)"], limits: [], tables: [],
      figures: [{ code: "CONTRACT_MARGIN", title: "Marge par contrat", module: "finance", status: "METHOD_NOT_VALIDATED", value: null, unit: null, digits: 0,
        detail: "", definition: "Méthode à valider", source: "aucune", period: "NONE", link: "/juridique" }] }] }));
  show();
  fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "LOSS_MAKING_CONTRACTS" } });
  expect(await screen.findByText("Méthode non validée — aucun chiffre produit")).toBeTruthy();
  expect(screen.getAllByText("Méthode non validée").length).toBeGreaterThan(0);
  expect(screen.getByText(/aucun contrat désigné/)).toBeTruthy();
});

it("change site et période ; la reformulation IA n'est proposée que si la passerelle est disponible", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "COSTLIEST_VEHICLES" } });
  fireEvent.change(screen.getByLabelText("Site"), { target: { value: "" } });
  fireEvent.change(screen.getByLabelText("Période"), { target: { value: "90" } });
  await waitFor(() => expect(vi.mocked(read)).toHaveBeenLastCalledWith("/copilot/ask", {
    query: { question: "COSTLIEST_VEHICLES", site_id: null, period_days: 90, with_ai: false },
  }));
  cleanup();
  const on = { available: true, reason: null, text: "Un engin coûte plus que les autres.", model: "modele-fictif" } as const;
  mockApi(answer({ ai: on }), catalog({ available: true, reason: "NOT_REQUESTED", text: null, model: null }));
  show();
  fireEvent.change(await screen.findByLabelText("Question"), { target: { value: "COSTLIEST_VEHICLES" } });
  fireEvent.click(screen.getByLabelText(/Demander une reformulation IA/));
  await waitFor(() => expect(vi.mocked(read)).toHaveBeenLastCalledWith("/copilot/ask", {
    query: { question: "COSTLIEST_VEHICLES", site_id: "s1", period_days: 30, with_ai: true },
  }));
  expect(await screen.findByRole("heading", { name: "Reformulation IA (modèle modele-fictif)" })).toBeTruthy();
  expect(screen.queryByText("Calcul déterministe — IA non activée")).toBeNull();
});

it("refuse l'écran sans la permission du copilote, sans appel au serveur", () => {
  grants = [{ role_code: "HR", scope_type: "TENANT", site_id: null }];
  show();
  expect(screen.getByRole("alert").textContent).toContain("Vous n'avez pas accès à cette page.");
  expect(vi.mocked(read)).not.toHaveBeenCalled();
});
