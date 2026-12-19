import { expect, test } from "@playwright/test";

import { demo, login, open } from "./demo";

// FINAL99 P12-07 / P12-08 (docs/AI_COPILOT.md, docs/AI_GATEWAY.md) : lecture seule sur le jeu DEMO.
// Le copilote ne propose que le registre fermé et dit que l'IA n'est pas activée ; le centre de pilotage IA montre
// l'état réel de la passerelle (coupée en CI) sans jamais présenter un service comme actif.

test("direction : copilote sur registre fermé, réponse calculée avec sources, sans IA", async ({ page }) => {
  await login(page, demo("DIRECTION"));
  await open(page, "Copilote");
  await expect(page.getByRole("heading", { level: 1, name: "Copilote" })).toBeVisible();
  await expect(page.getByText("Calcul déterministe — IA non activée").first()).toBeVisible();
  // Aucune saisie libre dans la page.
  await expect(page.locator("main").getByRole("textbox")).toHaveCount(0);
  await page.getByLabel("Question").selectOption("HSE_FOLLOW_UP");
  const answer = page.locator("article[data-status]");
  await expect(answer).toBeVisible();
  await expect(answer).toHaveAttribute("data-status", /^(ANSWERED|NOT_AUTHORIZED)$/);
  await expect(answer.getByText(/Calculé le/)).toBeVisible();
  await expect(answer.getByText(/Aucune IA/)).toBeVisible();
  await page.getByLabel("Période").selectOption("7");
  await expect(answer.getByText(/\(7 jours\)/)).toBeVisible();
  // La question sans méthode validée ne produit aucun chiffre.
  await page.getByLabel("Question").selectOption("LOSS_MAKING_CONTRACTS");
  await expect(page.locator("article[data-status]")).toHaveAttribute("data-status", /^(METHOD_NOT_VALIDATED|NOT_AUTHORIZED)$/);
});

test("direction : centre de pilotage IA, passerelle coupée, rien d'actif, compteurs non inventés", async ({ page }) => {
  await login(page, demo("DIRECTION"));
  await open(page, "Pilotage IA");
  await expect(page.getByRole("heading", { level: 1, name: "Pilotage IA" })).toBeVisible();
  await expect(page.locator("[data-gateway-status]")).toHaveAttribute("data-gateway-status", "DISABLED");
  const features = page.locator("tr[data-feature]");
  await expect(features).toHaveCount(3);
  for (const status of await features.evaluateAll((rows) => rows.map((r) => r.getAttribute("data-status")))) {
    expect(["DISABLED", "NOT_QUALIFIED"]).toContain(status);
  }
  await expect(page.locator("tr[data-measure=CALLS]")).toContainText("non mesuré");
});

test("ressources humaines : ni Copilote ni Pilotage IA dans le menu, accès direct refusé", async ({ page }) => {
  await login(page, demo("HR"));
  const nav = page.getByRole("navigation", { name: "Navigation principale" });
  await expect(nav.getByRole("link", { name: "Copilote", exact: true })).toHaveCount(0);
  await expect(nav.getByRole("link", { name: "Pilotage IA", exact: true })).toHaveCount(0);
  for (const route of ["/copilote", "/pilotage-ia"]) {
    await page.goto(route);
    await expect(page.getByRole("alert")).toContainText("Vous n'avez pas accès à cette page.");
  }
});
