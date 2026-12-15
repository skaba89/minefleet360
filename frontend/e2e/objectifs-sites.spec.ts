import { expect, test } from "@playwright/test";

import { account, apiLogin, dispatcherSite, uiLogin } from "./fixtures";

// Lot 17 : objectifs par site. Un responsable d'exploitation saisit dans l'écran une cible de disponibilité
// (valeur fictive), la retrouve dans l'historique, puis la voit au tableau de bord sous la tuile, sans jugement.
// Un répartiteur, qui ne lit pas la fiabilité, ne voit pas cet objectif ; une saisie avec une version périmée est
// refusée (409).
const WORKSPACE = "fictif-transport";

test("objectifs par site : saisie, historique, écart au tableau de bord, droits et concurrence", async ({ page, request, browser }) => {
  test.setTimeout(120_000);
  const ops = account("OPS_MANAGER", WORKSPACE);
  const opsHeaders = await apiLogin(request, ops);
  const dispatcher = account("DISPATCHER", WORKSPACE);
  const site = await dispatcherSite(request, await apiLogin(request, dispatcher));
  const url = `/api/v1/sites/${site}/objectives`;
  const before = await (await request.get(url, { headers: opsHeaders })).json();
  const availability = before.indicators.find((i: { indicator: string }) => i.indicator === "TECHNICAL_AVAILABILITY");
  const target = `${80 + Math.floor(Math.random() * 15)}`;
  const reason = `Cible fictive E2E ${Math.random().toString(36).slice(2, 7)}`;

  // Le site choisi vit dans l'application (pas dans l'URL) : navigation par les liens, sans rechargement.
  await uiLogin(page, ops);
  await page.locator(".site-picker select").selectOption(site);
  const indicators = page.getByRole("region", { name: "Indicateurs sur la période" });
  await indicators.getByRole("link", { name: "Objectifs par site" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Objectifs par site" })).toBeVisible();
  await page.getByRole("button", { name: "Saisir un objectif : Disponibilité technique" }).click();
  const form = page.getByRole("form", { name: "Objectif : Disponibilité technique" });
  await form.getByLabel("Valeur cible", { exact: true }).fill(target);
  await form.getByLabel("Sens souhaité").selectOption("INCREASE");
  await form.getByLabel("Motif").fill(reason);
  await form.getByRole("button", { name: "Enregistrer la version" }).click();
  const row = page.getByRole("row").filter({ has: page.getByRole("rowheader", { name: "Disponibilité technique" }) });
  await expect(row).toContainText(`${target} % (hausse souhaitée)`);
  await expect(row.getByRole("list", { name: "Historique : Disponibilité technique" })).toContainText(`Version ${availability.latest_version + 1}`);
  await expect(row).toContainText(reason);

  // Version périmée (lue avant la saisie) : refus, rien n'est écrit.
  const stale = await request.post(url, {
    headers: opsHeaders,
    data: { indicator: "TECHNICAL_AVAILABILITY", expected_version: availability.latest_version, target_value: "1", unit: "%", direction: "INCREASE", reason: "Course fictive" },
  });
  expect(stale.status(), await stale.text()).toBe(409);

  // Tableau de bord : la période affichée s'arrête avant la saisie, qui ne la couvre donc pas encore : aucune cible
  // ni aucun écart inventés, seulement une ligne factuelle (docs/OBJECTIFS_SITES.md).
  await page.goBack();
  const tile = indicators.getByRole("link", { name: /Disponibilité technique/ });
  await expect(tile).toContainText(/Objectif non défini|Objectif modifié pendant la période : pas d'écart/);
  await expect(tile).not.toContainText("écart : ");

  // Le répartiteur ne lit pas la fiabilité : l'objectif de disponibilité ne lui est pas rendu.
  const context = await browser.newContext();
  const other = await context.newPage();
  await uiLogin(other, dispatcher);
  await other.locator(".site-picker select").selectOption(site);
  await other.getByRole("region", { name: "Indicateurs sur la période" }).getByRole("link", { name: "Objectifs par site" }).click();
  await expect(other.getByRole("rowheader", { name: "Temps de rotation" })).toBeVisible();
  await expect(other.getByRole("rowheader", { name: "Disponibilité technique" })).toHaveCount(0);
  await context.close();
});
