import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { account, apiLogin, type Account } from "../e2e/fixtures";

/**
 * Déclaration d'incident HSE sans réseau, de bout en bout : file IndexedDB réelle, service worker réel,
 * coupure simulée par le navigateur, synchronisation unique acquittée par le serveur.
 */
const dispatcher = () => account("DISPATCHER");

async function incidentsTitled(request: APIRequestContext, title: string): Promise<number> {
  const headers = await apiLogin(request, account("HSE"));
  const resp = await request.get("/api/v1/hse/incidents", { headers, params: { page_size: 200 } });
  expect(resp.status()).toBe(200);
  const items = (await resp.json()).items as { title: string }[];
  return items.filter((i) => i.title === title).length;
}

/** Connexion valable sur écran étroit (menu replié) comme sur poste de travail. */
async function uiLogin(page: Page, a: Account): Promise<void> {
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(a.workspace);
  await page.getByLabel("Adresse e-mail").fill(a.email);
  await page.getByLabel("Mot de passe").fill(a.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

async function declare(page: Page, title: string, submit: string): Promise<void> {
  const form = page.getByRole("form", { name: /Déclarer un incident/ });
  if (!(await form.isVisible())) {
    await page.getByRole("button", { name: /Déclarer (un|un autre) incident/ }).first().click();
  }
  await page.getByLabel("Titre").fill(title);
  await page.getByLabel("Description des faits").fill("Constat fictif saisi pendant une coupure réseau.");
  await page.getByRole("button", { name: submit }).click();
}

/**
 * Le clic d'envoi peut tomber pendant une re-renderisation React et ne jamais déclencher la soumission
 * (événement perdu sur un noeud remplacé : formulaire toujours affiché, aucun appel, aucune erreur).
 * La fermeture du formulaire est la preuve que la soumission a été prise en compte ; sinon on recommence.
 */
async function declareUntilClosed(page: Page, title: string, submit: string): Promise<void> {
  await declare(page, title, submit);
  const form = page.getByRole("form", { name: /Déclarer un incident/ });
  try {
    await expect(form).toBeHidden({ timeout: 3_000 });
  } catch {
    await declare(page, title, submit);
  }
}

async function openHse(page: Page): Promise<void> {
  const menu = page.getByRole("button", { name: "Afficher le menu" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("link", { name: "Sécurité (HSE)" }).click();
  await expect(page.getByRole("heading", { name: "Sécurité (HSE)" })).toBeVisible();
}

async function waitForServiceWorker(page: Page): Promise<void> {
  // ready indique qu'un worker est actif, pas que cet onglet est contrôlé ni que
  // le shell de production est entièrement disponible en cache hors réseau.
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  // `waitForFunction` n'attend pas une condition asynchrone : il rend la main dès la première promesse, même
  // fausse. Le test coupait alors parfois le réseau avant que le profil terrain soit mémorisé.
  await expect.poll(() => page.evaluate(async () => {
    if (!navigator.serviceWorker.controller) return false;
    const shell = await caches.match("/index.html");
    const raw = localStorage.getItem("minefleet-field-profile-v1");
    if (!shell || !raw) return false;
    try {
      const profile = JSON.parse(raw) as { sites?: unknown[] };
      return Array.isArray(profile.sites) && profile.sites.length > 0;
    } catch {
      return false;
    }
  }), { timeout: 20_000 }).toBe(true);
}

test("déclaration sans réseau, synchronisée une seule fois au retour du réseau", async ({ page, context, request }) => {
  const title = `Hors ligne ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page);
  await context.setOffline(true);
  await declareUntilClosed(page, title, "Enregistrer sur l'appareil");
  const queue = page.getByRole("region", { name: "Déclarations saisies sur cet appareil" });
  await expect(queue.getByText("En attente de synchronisation")).toBeVisible();
  expect(await incidentsTitled(request, title)).toBe(0);

  await context.setOffline(false);
  await expect(queue.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 20_000 });
  expect(await incidentsTitled(request, title)).toBe(1);
  // Nouvelle passe : rien n'est renvoyé.
  await page.reload();
  await expect(page.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible();
  expect(await incidentsTitled(request, title)).toBe(1);
});

test("réponse perdue : l'incident créé n'est pas dupliqué au rejeu", async ({ page, request }) => {
  const title = `Réponse perdue ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page);
  let dropped = false;
  await page.route("**/api/v1/hse/incidents", async (route) => {
    if (route.request().method() === "POST" && !dropped) {
      dropped = true;
      await route.fetch(); // le serveur traite la requête…
      await route.abort("connectionreset"); // …mais la réponse n'arrive jamais
      return;
    }
    await route.continue();
  });
  await declareUntilClosed(page, title, "Enregistrer la déclaration");
  await expect(page.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 20_000 });
  expect(dropped).toBe(true);
  expect(await incidentsTitled(request, title)).toBe(1);
});

test("deux onglets reconnectés ensemble n'envoient qu'une fois", async ({ context, request }) => {
  const title = `Deux onglets ${Date.now()}`;
  const first = await context.newPage();
  await uiLogin(first, dispatcher());
  await openHse(first);
  await context.setOffline(true);
  // Même garde que les autres scénarios (#434) : un clic perdu pendant une re-renderisation laissait le
  // formulaire ouvert sans rien mettre en file (échec chromium observé en CI le 2026-11-16, PR #452).
  await declareUntilClosed(first, title, "Enregistrer sur l'appareil");
  await expect(first.getByText("En attente de synchronisation")).toBeVisible();
  const second = await context.newPage();
  await context.setOffline(false);
  await second.goto("/hse");
  await expect(second.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 20_000 });
  await expect(first.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 40_000 });
  expect(await incidentsTitled(request, title)).toBe(1);
});

test("ouverture de l'application sans réseau puis reconnexion", async ({ page, context, request }) => {
  const title = `Démarrage hors ligne ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page); // mémorise le profil terrain (sites déclarables)
  await waitForServiceWorker(page);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole("heading", { name: /mode hors ligne/ })).toBeVisible();
  await declareUntilClosed(page, title, "Enregistrer sur l'appareil");
  await expect(page.getByText("En attente de synchronisation", { exact: true })).toBeVisible();
  await context.setOffline(false);
  // Session rétablie par le cookie de rafraîchissement, puis synchronisation depuis l'écran HSE.
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible({ timeout: 20_000 });
  await openHse(page);
  await expect(page.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 20_000 });
  expect(await incidentsTitled(request, title)).toBe(1);
});

// Essai iPhone réel du 17-12-2026 : saisie en mode hors ligne restreint, téléphone redémarré, application rouverte
// avec le réseau sur un autre écran que HSE. La saisie restait « en attente » plus d'une heure. Ce parcours rejoue
// ce cas sans ouvrir l'écran HSE ni toucher au bouton de synchronisation.
test("saisie hors ligne envoyée seule quand l'application est rouverte en ligne sur un autre écran", async ({ page, context, request }) => {
  const title = `Rouverte en ligne ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page);
  await waitForServiceWorker(page);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole("heading", { name: /mode hors ligne/ })).toBeVisible();
  await declareUntilClosed(page, title, "Enregistrer sur l'appareil");
  await expect(page.getByText("En attente de synchronisation", { exact: true })).toBeVisible();
  await page.close();

  await context.setOffline(false);
  const reopened = await context.newPage();
  await reopened.goto("/");
  await expect(reopened.getByRole("button", { name: "Se déconnecter" })).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => incidentsTitled(request, title), { timeout: 45_000 }).toBe(1);
});

// P11-02 (essai iPhone du 18-12-2026 : ni incident sur le serveur, ni saisie « en attente » sur l'appareil). Avant la
// correction, une déclaration envoyée « en ligne » n'existait qu'en mémoire jusqu'à la réponse : application fermée ou
// suspendue pendant un envoi resté pendant (réseau faible), elle disparaissait. Elle est désormais enregistrée sur
// l'appareil AVANT l'envoi et repart seule à la réouverture, une seule fois. Interception de requête : exclu sous
// WebKit comme les autres parcours « réponse perdue » (voir playwright.field.config.ts).
test("réponse perdue : application fermée pendant un envoi en ligne resté pendant, la saisie repart à la réouverture", async ({ page, context, request }) => {
  const title = `Envoi pendant ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page);
  await waitForServiceWorker(page);
  let held = false;
  await page.route("**/api/v1/hse/incidents", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    held = true;
    await new Promise<void>(() => undefined); // la requête n'atteint jamais le serveur
  });
  await declare(page, title, "Enregistrer la déclaration");
  await expect.poll(() => held).toBe(true);
  // La saisie est déjà dans la file de l'appareil pendant l'envoi.
  await expect.poll(() => page.evaluate(() => new Promise<number>((resolve, reject) => {
    const open = indexedDB.open("minefleet-field-outbox-v1");
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const count = open.result.transaction("operations").objectStore("operations").count();
      count.onsuccess = () => {
        open.result.close();
        resolve(count.result);
      };
    };
  }))).toBe(1);
  expect(await incidentsTitled(request, title)).toBe(0);
  await page.close();

  const reopened = await context.newPage();
  await reopened.goto("/");
  await expect(reopened.getByRole("button", { name: "Se déconnecter" })).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => incidentsTitled(request, title), { timeout: 45_000 }).toBe(1);
});

// Hypothèse de l'essai iPhone réel du 17-12-2026 : application installée iOS rouverte avec le réseau, mais
// `navigator.onLine` resté faux. Le réseau est réellement disponible ici ; seul l'état annoncé par le navigateur ment.
// Avant la correction P9-02, la saisie restait en attente indéfiniment. Cette émulation ne prouve pas la correction
// sur un iPhone réel : l'essai physique reste à refaire.
test("saisie envoyée quand le navigateur se croit hors ligne alors que le serveur répond", async ({ page, context, request }) => {
  const title = `Réseau mal annoncé ${Date.now()}`;
  await uiLogin(page, dispatcher());
  await openHse(page);
  await waitForServiceWorker(page);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByRole("heading", { name: /mode hors ligne/ })).toBeVisible();
  await declareUntilClosed(page, title, "Enregistrer sur l'appareil");
  await expect(page.getByText("En attente de synchronisation", { exact: true })).toBeVisible();
  await page.close();

  await context.setOffline(false);
  await context.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "onLine", { configurable: true, get: () => false });
  });
  const reopened = await context.newPage();
  await reopened.goto("/");
  await expect(reopened.getByRole("button", { name: "Se déconnecter" })).toBeVisible({ timeout: 20_000 });
  await expect.poll(() => incidentsTitled(request, title), { timeout: 45_000 }).toBe(1);
});

test("la déconnexion volontaire prévient puis efface la file locale", async ({ page, context }) => {
  await uiLogin(page, dispatcher());
  await openHse(page);
  await context.setOffline(true);
  await declareUntilClosed(page, `Non envoyée ${Date.now()}`, "Enregistrer sur l'appareil");
  await expect(page.getByText("En attente de synchronisation")).toBeVisible();
  // P8-09 : fenêtre accessible (plus de window.confirm) qui annonce les nombres exacts et ce qui sera supprimé.
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Se déconnecter de cet appareil ?" });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText("1 saisie(s) en attente d'envoi et 0 saisie(s) refusée(s) conservée(s) sur cet appareil");
  await expect(dialog.getByRole("list", { name: "Supprimé de cet appareil" })).toContainText("1 saisie(s) en attente d'envoi");
  // Sans réseau : pas d'envoi proposé ; la suppression exige une case cochée.
  await expect(dialog.getByRole("button", { name: "Envoyer maintenant" })).toHaveCount(0);
  await expect(dialog.getByRole("button", { name: "Supprimer de l'appareil et se déconnecter" })).toBeDisabled();
  await dialog.getByRole("button", { name: "Annuler" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("En attente de synchronisation")).toBeVisible();
  await context.setOffline(false);
});

