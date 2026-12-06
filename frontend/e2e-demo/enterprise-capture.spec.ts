import { expect, test } from "@playwright/test";

import { demo, login } from "./demo";

for (const viewport of [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 900 },
]) {
  test(`Enterprise dashboard — ${viewport.width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await login(page, demo("AUDITOR"));
    await expect(page.getByText("Véhicules disponibles", { exact: true })).toBeVisible();
    await expect(page.getByRole("note").filter({ hasText: "Espace de démonstration" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`enterprise-dashboard-${viewport.width}.png`), fullPage: true });
  });
}
