import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { countUnrecorded } from "../lib/hseOfflineSync";
import { Layout } from "./Layout";

// Avertissement de déconnexion : il doit décrire ce que fait réellement la purge (lot 14, #1004) — seules les
// saisies et brouillons du compte qui se déconnecte sont effacés ; celles des autres comptes restent sur l'appareil.
const logout = vi.fn(async () => {});
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({
    user_account_id: "11111111-1111-4111-8111-111111111111",
    workspace_code: "demo-bauxite",
    display_name: "Agent terrain",
    tenant_display_name: "Société fictive",
    timezone: "Africa/Conakry",
    grants: [],
    is_demo: false,
    mfa_enrollment_required: false,
  }),
  useAuth: () => ({ logout }),
}));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ sites: [], siteId: null, setSiteId: vi.fn() }) }));
vi.mock("../lib/hseOfflineSync", () => ({
  accountOf: (me: { workspace_code: string; user_account_id: string }) => ({ tenantId: me.workspace_code, userId: me.user_account_id }),
  countUnrecorded: vi.fn(),
}));
vi.mock("./Connectivity", () => ({ ConnectivityStatus: () => null }));
vi.mock("./OfflineQueueStatus", () => ({ OfflineQueueStatus: () => null }));
vi.mock("../pages/AdminPages", () => ({ canAdminister: () => false }));
vi.mock("../pages/SecurityPage", () => ({ SecurityPage: () => null }));

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><Layout /></MemoryRouter></QueryClientProvider>);
}

let confirmed: string[] = [];
let answer = true;
beforeEach(() => {
  confirmed = [];
  answer = true;
  logout.mockClear();
  vi.stubGlobal("confirm", (message: string) => {
    confirmed.push(message);
    return answer;
  });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("n'annonce que l'effacement des saisies du compte qui se déconnecte, pas celles des autres comptes", async () => {
  vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 2, rejected: 1 });
  show();
  fireEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
  await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  expect(confirmed).toHaveLength(1);
  const message = confirmed[0]!;
  expect(message).toContain("2 déclaration(s) saisie(s) sur cet appareil ne sont pas encore synchronisées");
  expect(message).toContain("1 saisie(s) refusée(s) par le serveur restent à relire");
  // Ancien texte faux : la purge ne vide plus tout l'appareil depuis le lot 14.
  expect(message).not.toMatch(/Tout sera supprimé/);
  expect(message).toContain("Vos saisies et brouillons seront supprimés de cet appareil");
  expect(message).toContain("celles des autres comptes y restent");
  expect(message).toMatch(/Se déconnecter quand même \?$/);
});

it("reste connecté si l'avertissement est refusé, et ne demande rien sans saisie en attente", async () => {
  vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 1, rejected: 0 });
  answer = false;
  show();
  fireEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
  await waitFor(() => expect(confirmed).toHaveLength(1));
  expect(logout).not.toHaveBeenCalled();
  cleanup();

  vi.mocked(countUnrecorded).mockResolvedValue({ waiting: 0, rejected: 0 });
  confirmed = [];
  show();
  fireEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
  await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  expect(confirmed).toHaveLength(0);
});
