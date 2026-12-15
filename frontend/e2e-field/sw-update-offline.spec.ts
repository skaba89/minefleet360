import { copyFileSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, test, type Page } from "@playwright/test";

/**
 * Mise à jour du shell PWA par le vrai service worker (Chromium, bureau et émulation Android).
 * - Une nouvelle version complète, ouverte en ligne, devient le shell du prochain démarrage hors ligne (sinon le
 *   téléphone redémarre hors ligne sur le code de sa toute première installation).
 * - Une version publiée dont le script n'est pas téléchargeable ne devient jamais ce shell (sinon l'application reste
 *   blanche hors ligne et les saisies locales sont inaccessibles).
 *
 * Simulation d'un déploiement : index.html du build servi est remplacé le temps du test (script copié sous un autre
 * nom, ou script absent : le serveur de prévisualisation répond alors index.html en 200). Le routage Playwright n'est
 * pas utilisé : il court-circuite le service worker. Émulation seulement : la mise en veille et l'éviction du
 * stockage d'un Android réel ne sont pas reproduites ici.
 */

const DIST = resolve(process.cwd(), "dist");
const INDEX = resolve(DIST, "index.html");

/** Script de l'application référencé par index.html du build (nom sans extension). */
function currentScript(html: string): string {
  const name = /\/assets\/(index-[^".]+)\.js/.exec(html)?.[1];
  expect(name).toBeTruthy();
  return name!;
}

async function controlledShell(page: Page): Promise<void> {
  await page.goto("/connexion");
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  // Un rechargement en ligne garantit que la page est contrôlée par le worker actif.
  await page.reload();
  await expect.poll(() => page.evaluate(async () => {
    if (!navigator.serviceWorker.controller) return false;
    const shell = await caches.match("/index.html");
    return shell ? /\/assets\/index-[^"]+\.js/.test(await shell.text()) : false;
  }), { timeout: 20_000 }).toBe(true);
}

test("une version publiée incomplète ne remplace pas le shell hors ligne : l'application démarre sans réseau", async ({ page, context }) => {
  const original = readFileSync(INDEX, "utf8");
  const script = currentScript(original);
  // Script absent, nom de même longueur que l'original.
  const broken = original.replace(`/assets/${script}.js`, `/assets/index-${"z".repeat(script.length - "index-".length)}.js`);
  await controlledShell(page);
  try {
    writeFileSync(INDEX, broken);
    // Navigation en ligne vers la version incomplète : le worker tente de la garder comme shell.
    await page.goto("/connexion");
    await page.waitForTimeout(1_500);
  } finally {
    writeFileSync(INDEX, original);
  }
  await context.setOffline(true);
  try {
    await page.reload();
    await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
    const shell = await page.evaluate(async () => (await (await caches.match("/index.html", { ignoreVary: true }))?.text()) ?? "");
    expect(shell).toContain(`/assets/${script}.js`);
  } finally {
    await context.setOffline(false);
  }
});

test("une nouvelle version complète ouverte en ligne devient le shell du démarrage hors ligne", async ({ page, context }) => {
  const original = readFileSync(INDEX, "utf8");
  const script = currentScript(original);
  // « Nouvelle version » : même code sous un autre nom versionné (même longueur).
  const next = `index-${"y".repeat(script.length - "index-".length)}`;
  const copy = resolve(DIST, `assets/${next}.js`);
  await controlledShell(page);
  try {
    copyFileSync(resolve(DIST, `assets/${script}.js`), copy);
    writeFileSync(INDEX, original.replace(`/assets/${script}.js`, `/assets/${next}.js`));
    await page.goto("/connexion");
    await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
    // Le serveur peut ajouter `Vary` : le worker compare sans en tenir compte, la vérification aussi.
    await expect.poll(() => page.evaluate(async (name) => {
      const shell = await caches.match("/index.html", { ignoreVary: true });
      const asset = await caches.match(`/assets/${name}.js`, { ignoreVary: true });
      return Boolean(shell && asset && (await shell.text()).includes(name));
    }, next), { timeout: 10_000 }).toBe(true);
    writeFileSync(INDEX, original);
    await context.setOffline(true);
    await page.reload();
    await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
  } finally {
    writeFileSync(INDEX, original);
    rmSync(copy, { force: true });
    await context.setOffline(false);
  }
});
