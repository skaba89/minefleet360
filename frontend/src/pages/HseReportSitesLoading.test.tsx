/**
 * P11-02 (parcours S9, CI du 18-12-2026) : la liste des sites arrivait 700 ms après l'ouverture du formulaire. Le clic
 * « Enregistrer la déclaration » tombait sur un site obligatoire vide : le navigateur bloquait l'envoi sans message,
 * aucune requête ne partait et la saisie restait à l'écran. Le bouton attend désormais la liste et le dit.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import { call, read } from "../api/client";
import { HsePage } from "./HsePages";

const me = {
  workspace_code: "espace-fictif",
  user_account_id: "user-1",
  display_name: "Agent fictif",
  timezone: "Africa/Conakry",
  grants: [{ role_code: "DISPATCHER", scope_type: "SITE", site_id: "site-1" }],
};
let sites: { site_id: string; code: string; name: string; timezone: string }[] = [];

vi.mock("../auth/AuthContext", () => ({ useMe: () => me, useAuth: () => ({ fieldProfile: null, retrySession: vi.fn() }) }));
vi.mock("../site/SiteContext", () => ({
  useSites: () => ({ siteId: null, sites, timezoneOf: () => "Africa/Conakry" }),
}));
vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  read: vi.fn(),
  call: vi.fn(),
}));

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const view = render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <HsePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  return { client, view };
}

beforeEach(() => {
  vi.mocked(read).mockResolvedValue({ items: [], total: 0, page: 1, page_size: 50 } as never);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  sites = [];
});

it("tant que les sites ne sont pas chargés, l'envoi est désactivé et annoncé, jamais un clic muet", () => {
  const { client, view } = show();
  fireEvent.click(screen.getByRole("button", { name: "Déclarer un incident" }));
  const submit = screen.getByRole("button", { name: "Enregistrer la déclaration" }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  expect(screen.getByText("Chargement des sites de déclaration…")).toBeTruthy();
  fireEvent.click(submit);
  expect(call).not.toHaveBeenCalled();

  // La liste arrive : le site est choisi seul et l'envoi devient possible.
  sites = [{ site_id: "site-1", code: "MINE", name: "Mine fictive", timezone: "Africa/Conakry" }];
  view.rerender(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <HsePage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect((screen.getByRole("button", { name: "Enregistrer la déclaration" }) as HTMLButtonElement).disabled).toBe(false);
  expect(screen.queryByText("Chargement des sites de déclaration…")).toBeNull();
  client.clear();
});
