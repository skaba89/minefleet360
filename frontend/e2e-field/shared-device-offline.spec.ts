import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { account, apiLogin, type Account } from "../e2e/fixtures";

/**
 * Tablette partagée (décision n° 12) : deux comptes de deux sociétés fictives sur le même navigateur. File IndexedDB
 * réelle, sessions réelles. Une session qui expire (révoquée côté serveur) ne doit jamais effacer les saisies en
 * attente de l'autre compte, ni les lui montrer, ni les envoyer avec son jeton.
 */
const alpha = () => account("DISPATCHER", "fictif-minier");
const beta = () => account("DISPATCHER", "fictif-transport");

async function incidentsTitled(request: APIRequestContext, workspace: string, title: string): Promise<number> {
  const headers = await apiLogin(request, account("HSE", workspace));
  const resp = await request.get("/api/v1/hse/incidents", { headers, params: { page_size: 200 } });
  expect(resp.status()).toBe(200);
  return ((await resp.json()).items as { title: string }[]).filter((i) => i.title === title).length;
}

async function uiLogin(page: Page, a: Account): Promise<void> {
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(a.workspace);
  await page.getByLabel("Adresse e-mail").fill(a.email);
  await page.getByLabel("Mot de passe").fill(a.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

async function openHse(page: Page): Promise<void> {
  const menu = page.getByRole("button", { name: "Afficher le menu" });
  if (await menu.isVisible()) await menu.click();
  await page.getByRole("link", { name: "Sécurité (HSE)" }).click();
  await expect(page.getByRole("heading", { name: "Sécurité (HSE)" })).toBeVisible();
}

/** Déclaration dont l'envoi échoue (réseau coupé pour cette route seulement) : elle reste en file, en attente. */
async function declarePending(page: Page, title: string): Promise<void> {
  const form = page.getByRole("form", { name: /Déclarer un incident/ });
  for (let attempt = 0; attempt < 2; attempt += 1) {
    if (!(await form.isVisible())) await page.getByRole("button", { name: /Déclarer (un|un autre) incident/ }).first().click();
    await page.getByLabel("Titre").fill(title);
    await page.getByLabel("Description des faits").fill("Constat fictif saisi sur une tablette partagée.");
    await page.getByRole("button", { name: "Enregistrer la déclaration" }).click();
    try {
      await expect(form).toBeHidden({ timeout: 3_000 });
      break;
    } catch {
      // Clic perdu pendant une re-renderisation (voir hse-offline.spec.ts) : on recommence.
    }
  }
  const queue = page.getByRole("region", { name: "Déclarations saisies sur cet appareil" });
  await expect(queue.locator("strong", { hasText: title })).toBeVisible();
  await expect(queue.getByText("En attente de synchronisation").first()).toBeVisible();
}

/**
 * Expiration subie : la session du navigateur est révoquée côté serveur, puis l'application fait un appel sans
 * recharger la page (le 401 et l'échec du rafraîchissement déclenchent le traitement d'expiration).
 */
async function expireSession(page: Page, request: APIRequestContext, a: Account): Promise<void> {
  const headers = await apiLogin(request, a);
  const resp = await request.post("/api/v1/me/sessions/revoke-others", { headers });
  expect(resp.status()).toBe(200);
  // Écran encore jamais chargé dans cette session : son appel part, reçoit 401, et le rafraîchissement échoue.
  await page.getByRole("link", { name: "Mes sessions" }).click();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible({ timeout: 20_000 });
}

async function outboxSize(page: Page): Promise<number> {
  return page.evaluate(
    () =>
      new Promise<number>((resolve, reject) => {
        const open = indexedDB.open("minefleet-field-outbox-v1");
        open.onerror = () => reject(open.error);
        open.onsuccess = () => {
          const db = open.result;
          const count = db.transaction("operations").objectStore("operations").count();
          count.onsuccess = () => {
            db.close();
            resolve(count.result);
          };
          count.onerror = () => reject(count.error);
        };
      }),
  );
}

test("tablette partagée : l'expiration d'un compte garde les saisies de l'autre, chacune ne part qu'avec son auteur", async ({ page, request }) => {
  test.setTimeout(120_000); // quatre connexions, deux expirations, deux synchronisations
  const stamp = Date.now();
  const titleA = `Tablette A ${stamp}`;
  const titleB = `Tablette B ${stamp}`;
  // Aucune déclaration ne passe tant que la route est coupée.
  const cut = (route: import("@playwright/test").Route) =>
    route.request().method() === "POST" ? route.abort("internetdisconnected") : route.continue();
  await page.route("**/api/v1/hse/incidents", cut);

  // B saisit, puis sa session expire : sa saisie reste pour lui.
  await uiLogin(page, beta());
  await openHse(page);
  await declarePending(page, titleB);
  await expireSession(page, request, beta());

  // A saisit sur la même tablette, puis sa session expire à son tour.
  await uiLogin(page, alpha());
  await openHse(page);
  await declarePending(page, titleA);
  await page.getByRole("link", { name: /saisie\(s\) à envoyer/ }).click();
  await expect(page.getByRole("note").filter({ hasText: "autres comptes" })).toContainText("1 saisie(s) d'autres comptes attendent leur auteur");
  await expect(page.getByText(titleB)).toHaveCount(0);
  await expireSession(page, request, alpha());

  // B revient : il retrouve sa saisie, jamais celle de A ; elle part avec SA session.
  await uiLogin(page, beta());
  await page.goto("/mes-saisies");
  const queue = page.getByRole("region", { name: "Déclarations saisies sur cet appareil" });
  await expect(queue.locator("strong", { hasText: titleB })).toBeVisible();
  await expect(page.getByText(titleA)).toHaveCount(0);
  expect(await outboxSize(page)).toBe(2);
  await page.unroute("**/api/v1/hse/incidents", cut);
  await expect(queue.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 40_000 });
  expect(await incidentsTitled(request, "fictif-transport", titleB)).toBe(1);
  expect(await incidentsTitled(request, "fictif-transport", titleA)).toBe(0);

  // B se déconnecte : la saisie en attente de A n'est pas effacée ; A la retrouve et l'envoie lui-même.
  page.on("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: "Se déconnecter" }).click();
  await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  expect(await outboxSize(page)).toBe(1);
  await uiLogin(page, alpha());
  await page.goto("/mes-saisies");
  await expect(queue.getByText(/Synchronisé — HSE-\d{6}/)).toBeVisible({ timeout: 40_000 });
  expect(await incidentsTitled(request, "fictif-minier", titleA)).toBe(1);
  expect(await incidentsTitled(request, "fictif-minier", titleB)).toBe(0);
});
