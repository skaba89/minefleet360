import { expect, test } from "@playwright/test";

for (const viewport of [
  { width: 390, height: 844 },
  { width: 768, height: 1024 },
  { width: 1440, height: 900 },
]) {
  test(`connexion premium ${viewport.width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize(viewport);
    await page.goto("/connexion");
    const logo = page.getByRole("img", { name: "MINEFLEET 360" });
    await expect(logo).toBeVisible();
    await expect.poll(() => logo.evaluate((node) => (node as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    await expect(page.getByRole("link", { name: "DSIG CONSULTING" })).toHaveAttribute("href", "https://dsig-consulting.com");
    await expect(page.getByLabel("Code de l'espace de travail")).toBeVisible();
    await expect(page.getByLabel("Adresse e-mail")).toBeVisible();
    const password = page.locator("#lm-password");
    await expect(password).toHaveAttribute("type", "password");
    await page.getByRole("button", { name: "Afficher le mot de passe" }).click();
    await expect(password).toHaveAttribute("type", "text");
    await page.getByRole("button", { name: "Masquer le mot de passe" }).click();
    await expect(password).toHaveAttribute("type", "password");
    await expect(page.getByRole("button", { name: "Se connecter" })).toBeVisible();
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("premium-login.png"), fullPage: true });
  });
}
