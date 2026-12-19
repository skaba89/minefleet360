import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { syncAccount } from "../lib/hseOfflineSync";
import { inventoryBeforeLogout, type LogoutInventory } from "../lib/offlineLogout";
import { Layout } from "./Layout";

// Confirmation de déconnexion (P8-09, après le lot 14 #1004) : elle doit décrire ce que fait réellement la purge —
// seules les saisies, brouillons, profil terrain et kit du compte qui se déconnecte sont effacés ; celles des autres
// comptes et la quarantaine restent sur l'appareil. Plus de `window.confirm` : fenêtre accessible avec
// « Envoyer maintenant », « Annuler » et une suppression volontaire.
const logout = vi.fn(async () => {});
/** P9-24 : droits du compte simulé, modifiables par test (sélecteur de site). */
const account = vi.hoisted(() => ({ grants: [] as { role_code: string; scope_type: string; site_id: string | null }[] }));
vi.mock("../auth/AuthContext", () => ({
  useMe: () => ({
    user_account_id: "11111111-1111-4111-8111-111111111111",
    workspace_code: "demo-bauxite",
    display_name: "Agent terrain",
    tenant_display_name: "Société fictive",
    timezone: "Africa/Conakry",
    grants: account.grants,
    is_demo: false,
    mfa_enrollment_required: false,
  }),
  useAuth: () => ({ logout }),
}));
vi.mock("../site/SiteContext", () => ({ useSites: () => ({ sites: [], siteId: null, setSiteId: vi.fn() }) }));
vi.mock("../lib/hseOfflineSync", () => ({
  accountOf: (me: { workspace_code: string; user_account_id: string }) => ({ tenantId: me.workspace_code, userId: me.user_account_id }),
  syncAccount: vi.fn(),
}));
vi.mock("../lib/offlineLogout", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/offlineLogout")>()),
  inventoryBeforeLogout: vi.fn(),
}));
vi.mock("./Connectivity", () => ({ ConnectivityStatus: () => null }));
vi.mock("./OfflineQueueStatus", () => ({ OfflineQueueStatus: () => null }));
vi.mock("../pages/AdminPages", () => ({ canAdminister: () => false }));
vi.mock("../pages/SecurityPage", () => ({ SecurityPage: () => null }));

const NOTHING: LogoutInventory = {
  waiting: 0, rejected: 0, drafts: 0, recorded: 0, fieldProfile: false, inspectionKit: false, otherAccounts: 0, quarantined: 0,
};

function show() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(<QueryClientProvider client={client}><MemoryRouter><Layout /></MemoryRouter></QueryClientProvider>);
}

/** Description accessible de la fenêtre (aria-describedby), sans dépendre de jest-dom. */
function description(dialog: HTMLElement): string {
  return document.getElementById(dialog.getAttribute("aria-describedby") ?? "")?.textContent ?? "";
}
const button = (scope: HTMLElement, name: string) => within(scope).getByRole<HTMLButtonElement>("button", { name });

function setOnline(value: boolean) {
  Object.defineProperty(navigator, "onLine", { configurable: true, get: () => value });
}

const confirmSpy = vi.fn(() => true);
beforeEach(() => {
  account.grants = [];
  logout.mockReset();
  logout.mockResolvedValue(undefined);
  vi.mocked(syncAccount).mockReset();
  vi.mocked(inventoryBeforeLogout).mockReset();
  confirmSpy.mockClear();
  vi.stubGlobal("confirm", confirmSpy);
  setOnline(true);
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setOnline(true);
});

async function openLogout() {
  fireEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
  return screen.findByRole("alertdialog", { name: "Se déconnecter de cet appareil ?" });
}

it("annonce les nombres exacts, ce qui est supprimé et ce qui est conservé, et ne supprime que sur action volontaire", async () => {
  vi.mocked(inventoryBeforeLogout).mockResolvedValue({
    ...NOTHING, waiting: 2, rejected: 1, fieldProfile: true, otherAccounts: 3, quarantined: 1,
  });
  show();
  const dialog = await openLogout();
  expect(confirmSpy).not.toHaveBeenCalled();
  expect(description(dialog)).toBe("2 saisie(s) en attente d'envoi et 1 saisie(s) refusée(s) conservée(s) sur cet appareil. Si vous vous déconnectez, elles seront supprimées de cet appareil.");
  const removed = within(within(dialog).getByRole("list", { name: "Supprimé de cet appareil" })).getAllByRole("listitem");
  expect(removed.map((li) => li.textContent)).toEqual([
    "2 saisie(s) en attente d'envoi, jamais reçues par le serveur",
    "1 saisie(s) refusée(s) par le serveur, conservées jusqu'ici pour relecture",
    "votre profil terrain (démarrage hors ligne de l'application)",
  ]);
  const kept = within(within(dialog).getByRole("list", { name: "Conservé" })).getAllByRole("listitem");
  expect(kept.map((li) => li.textContent)).toEqual([
    "3 saisie(s) d'autres comptes de cette tablette, qui attendent leur auteur",
    "1 ancienne(s) saisie(s) mise(s) de côté (quarantaine), jamais effacée(s) sans action explicite",
    "tout ce que le serveur a déjà enregistré, consultable après reconnexion",
  ]);
  // Ancien texte faux : la purge ne vide pas tout l'appareil depuis le lot 14.
  expect(dialog.textContent).not.toMatch(/Tout sera supprimé/);

  // Ordre des actions : envoyer d'abord (réseau disponible), puis annuler ; la suppression exige une case cochée.
  const buttons = within(dialog).getAllByRole("button").map((b) => b.textContent);
  expect(buttons).toEqual(["Envoyer maintenant", "Annuler", "Supprimer de l'appareil et se déconnecter"]);
  expect(document.activeElement).toBe(button(dialog, "Envoyer maintenant"));
  const erase = within(dialog).getByRole("button", { name: "Supprimer de l'appareil et se déconnecter" });
  expect((erase as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(erase);
  expect(logout).not.toHaveBeenCalled();

  fireEvent.click(within(dialog).getByRole("checkbox", { name: /définitivement supprimées de cet appareil/ }));
  fireEvent.click(erase);
  await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
});

it("« Annuler » et Échap gardent la session ; sans saisie à perdre, aucune confirmation n'est demandée", async () => {
  vi.mocked(inventoryBeforeLogout).mockResolvedValue({ ...NOTHING, waiting: 1 });
  show();
  let dialog = await openLogout();
  fireEvent.click(within(dialog).getByRole("button", { name: "Annuler" }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  dialog = await openLogout();
  fireEvent(dialog, new Event("cancel", { cancelable: true }));
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(logout).not.toHaveBeenCalled();
  cleanup();

  // Un profil terrain seul se retélécharge : pas de saisie perdue, pas de confirmation.
  vi.mocked(inventoryBeforeLogout).mockResolvedValue({ ...NOTHING, fieldProfile: true, recorded: 4 });
  show();
  fireEvent.click(screen.getByRole("button", { name: "Se déconnecter" }));
  await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("un brouillon seul déclenche la confirmation (il ne disparaît plus en silence)", async () => {
  vi.mocked(inventoryBeforeLogout).mockResolvedValue({ ...NOTHING, drafts: 2 });
  show();
  const dialog = await openLogout();
  expect(description(dialog)).toBe("0 saisie(s) en attente d'envoi et 0 saisie(s) refusée(s) conservée(s) sur cet appareil, et 2 brouillon(s). Si vous vous déconnectez, elles seront supprimées de cet appareil.");
  // Rien à envoyer : pas de bouton d'envoi.
  expect(within(dialog).queryByRole("button", { name: "Envoyer maintenant" })).toBeNull();
  expect(document.activeElement).toBe(button(dialog, "Annuler"));
});

it("« Envoyer maintenant » envoie la file du compte puis permet une déconnexion sans perte", async () => {
  vi.mocked(inventoryBeforeLogout)
    .mockResolvedValueOnce({ ...NOTHING, waiting: 2 })
    .mockResolvedValue({ ...NOTHING, recorded: 2 });
  vi.mocked(syncAccount).mockResolvedValue({ kind: "done", synchronized: 2, rejected: 0, waiting: 0 });
  show();
  const dialog = await openLogout();
  fireEvent.click(within(dialog).getByRole("button", { name: "Envoyer maintenant" }));
  await waitFor(() => expect(within(dialog).getByRole("status").textContent).toContain("2 saisie(s) envoyée(s)."));
  expect(syncAccount).toHaveBeenCalledExactlyOnceWith({ tenantId: "demo-bauxite", userId: "11111111-1111-4111-8111-111111111111" });
  expect(description(dialog)).toMatch(/Plus aucune saisie en attente ni refusée/);
  expect(within(dialog).queryByRole("checkbox")).toBeNull();
  expect(within(dialog).queryByRole("button", { name: "Envoyer maintenant" })).toBeNull();
  fireEvent.click(within(dialog).getByRole("button", { name: "Se déconnecter" }));
  await waitFor(() => expect(logout).toHaveBeenCalledTimes(1));
});

it("envoi partiel : les saisies restantes sont recomptées et la suppression reste volontaire", async () => {
  vi.mocked(inventoryBeforeLogout)
    .mockResolvedValueOnce({ ...NOTHING, waiting: 3 })
    .mockResolvedValue({ ...NOTHING, waiting: 1, rejected: 1, recorded: 1 });
  vi.mocked(syncAccount).mockResolvedValue({ kind: "done", synchronized: 1, rejected: 1, waiting: 1 });
  show();
  const dialog = await openLogout();
  fireEvent.click(within(dialog).getByRole("button", { name: "Envoyer maintenant" }));
  await waitFor(() =>
    expect(within(dialog).getByRole("status").textContent).toContain("1 saisie(s) envoyée(s), 1 refusée(s) par le serveur, 1 toujours en attente (réseau ou serveur indisponible)."),
  );
  expect(description(dialog)).toMatch(/^1 saisie\(s\) en attente d'envoi et 1 saisie\(s\) refusée\(s\)/);
  expect(button(dialog, "Supprimer de l'appareil et se déconnecter").disabled).toBe(true);
  expect(logout).not.toHaveBeenCalled();
});

it("sans réseau : pas d'envoi proposé, et l'écran dit que rien n'est supprimé tant que le serveur n'a pas confirmé", async () => {
  setOnline(false);
  vi.mocked(inventoryBeforeLogout).mockResolvedValue({ ...NOTHING, waiting: 1 });
  show();
  const dialog = await openLogout();
  expect(within(dialog).queryByRole("button", { name: "Envoyer maintenant" })).toBeNull();
  expect(dialog.textContent).toContain("tant qu'elle ne l'est pas, rien n'est supprimé et votre session reste ouverte");
  // Révocation refusée faute de réseau : AuthContext ne purge rien et la session reste ouverte.
  logout.mockRejectedValue(new Error("Réseau indisponible"));
  fireEvent.click(within(dialog).getByRole("checkbox"));
  fireEvent.click(within(dialog).getByRole("button", { name: "Supprimer de l'appareil et se déconnecter" }));
  expect((await screen.findByRole("alert")).textContent).toContain("Déconnexion non confirmée par le serveur");
  expect(screen.queryByRole("alertdialog")).toBeNull();
});

it("une saisie arrivée entre l'annonce et la confirmation exige une nouvelle lecture", async () => {
  vi.mocked(inventoryBeforeLogout)
    .mockResolvedValueOnce({ ...NOTHING, waiting: 1 })
    .mockResolvedValue({ ...NOTHING, waiting: 2 });
  show();
  const dialog = await openLogout();
  fireEvent.click(within(dialog).getByRole("checkbox"));
  fireEvent.click(within(dialog).getByRole("button", { name: "Supprimer de l'appareil et se déconnecter" }));
  await waitFor(() => expect(within(dialog).getByRole("status").textContent).toContain("ont changé : relisez avant de confirmer"));
  expect(logout).not.toHaveBeenCalled();
  expect(description(dialog)).toMatch(/^2 saisie\(s\) en attente d'envoi/);
  expect(within(dialog).getByRole<HTMLInputElement>("checkbox").checked).toBe(false);
});

it("stockage illisible : la déconnexion n'est pas silencieuse, elle avertit avant toute suppression", async () => {
  vi.mocked(inventoryBeforeLogout).mockRejectedValue(new Error("IndexedDB bloqué"));
  show();
  const dialog = await openLogout();
  expect(description(dialog)).toMatch(/n'ont pas pu être lues : celles de votre compte qui s'y trouveraient seraient supprimées/);
  expect(button(dialog, "Supprimer de l'appareil et se déconnecter").disabled).toBe(true);
  expect(logout).not.toHaveBeenCalled();
});

// P8-18 thème sombre : préférence mémorisée (clé dédiée), relue au montage, appliquée au cadre et à <html>.
it("mémorise le thème choisi, l'applique au cadre et à <html>, et le retire à la sortie", () => {
  localStorage.clear();
  show();
  const shell = document.querySelector(".shell")!;
  expect(shell.getAttribute("data-enterprise-theme")).toBe("light");
  fireEvent.change(screen.getByLabelText("Thème"), { target: { value: "dark" } });
  expect(localStorage.getItem("minefleet-theme-v1")).toBe("dark");
  expect(shell.getAttribute("data-enterprise-theme")).toBe("dark");
  expect(document.documentElement.dataset.enterpriseTheme).toBe("dark");
  cleanup();
  expect(document.documentElement.dataset.enterpriseTheme).toBeUndefined();
  show();
  expect((screen.getByLabelText("Thème") as HTMLSelectElement).value).toBe("dark");
  expect(document.querySelector(".shell")!.getAttribute("data-enterprise-theme")).toBe("dark");
  localStorage.clear();
});

it("préférence mémorisée invalide : thème clair", () => {
  localStorage.setItem("minefleet-theme-v1", "violet");
  show();
  expect((screen.getByLabelText("Thème") as HTMLSelectElement).value).toBe("light");
  expect(document.querySelector(".shell")!.getAttribute("data-enterprise-theme")).toBe("light");
  expect(localStorage.getItem("minefleet-theme-v1")).toBeNull();
});

// P9-24 : sans lecture des sites (console plateforme, conducteur), la liste ne se charge jamais et le sélecteur ne
// proposerait que « Tous mes sites » : il est masqué ; les comptes qui lisent les sites le gardent.
it("masque le sélecteur de site sans effet et le garde pour un compte qui lit les sites", () => {
  account.grants = [{ role_code: "PLATFORM_ADMIN", scope_type: "PLATFORM", site_id: null }];
  show();
  expect(screen.queryByRole("combobox", { name: "Site" })).toBeNull();
  expect(screen.getByRole("combobox", { name: "Thème" })).toBeTruthy();
  cleanup();
  account.grants = [{ role_code: "OPS_MANAGER", scope_type: "TENANT", site_id: null }];
  show();
  expect(screen.getByRole("combobox", { name: "Site" })).toBeTruthy();
});

it("P12-07/P12-08 : Copilote et Pilotage IA n'apparaissent qu'avec leur permission", () => {
  const nav = () => screen.getByRole("navigation", { name: "Navigation principale" });
  account.grants = [{ role_code: "HR", scope_type: "TENANT", site_id: null }];
  show();
  expect(within(nav()).queryByRole("link", { name: "Copilote" })).toBeNull();
  expect(within(nav()).queryByRole("link", { name: "Pilotage IA" })).toBeNull();
  cleanup();
  account.grants = [{ role_code: "FINANCE", scope_type: "TENANT", site_id: null }];
  show();
  expect(within(nav()).getByRole("link", { name: "Copilote" }).getAttribute("href")).toBe("/copilote");
  expect(within(nav()).queryByRole("link", { name: "Pilotage IA" })).toBeNull();
  cleanup();
  account.grants = [{ role_code: "DIRECTION", scope_type: "TENANT", site_id: null }];
  show();
  expect(within(nav()).getByRole("link", { name: "Copilote" })).toBeTruthy();
  expect(within(nav()).getByRole("link", { name: "Pilotage IA" }).getAttribute("href")).toBe("/pilotage-ia");
});
