import { expect, test } from "@playwright/test";

import { demo, login } from "./demo";

for (const viewport of [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 900 },
]) {
  test(`Enterprise dashboard — ${viewport.width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await login(page, demo("AUDITOR"));
    await page.setViewportSize(viewport);
    if (viewport.width <= 900) {
      const menu = page.getByRole("button", { name: "Afficher le menu" });
      await expect(menu).toBeVisible();
      await menu.click();
      await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
      await menu.click();
      await expect(menu).toHaveAttribute("aria-expanded", "false");
    }
    await expect(page.getByText("Véhicules disponibles", { exact: true })).toBeVisible();
    await expect(page.getByText("Données actualisées automatiquement", { exact: true })).toBeVisible();
    const available = page.locator(".metric-card").filter({ has: page.getByText("Véhicules disponibles", { exact: true }) });
    await expect(available.locator("strong")).toHaveText(/^\d[\d\s]*$/);
    await expect(page.getByText("Part du parc disponible", { exact: true })).toBeVisible();
    const ratio = page.locator(".metric-card").filter({ has: page.getByText("Part du parc disponible", { exact: true }) });
    await expect(ratio.locator("strong")).toHaveText(/^\d+(,\d+)?\s%$/);
    await expect(page.getByRole("table").filter({ has: page.getByRole("columnheader", { name: "N° de parc" }) }).getByRole("row").nth(1)).toBeVisible();
    await expect(page.getByRole("note").filter({ hasText: "Espace de démonstration" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`enterprise-dashboard-${viewport.width}.png`), fullPage: true });
  });
}
