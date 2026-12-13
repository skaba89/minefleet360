import { expect, test, type Page } from "@playwright/test";

import { account } from "./fixtures";

/**
 * Onglets partagés (`.tabs`) : constat P09-D, les onglets d'Administration étaient tronqués à 768 px (barre à
 * défilement horizontal sans indice visible). Chaque onglet doit être entièrement visible aux trois formats de la
 * galerie, atteignable au clavier, avec un focus visible. La mesure est refaite avec l'espacement de texte de
 * WCAG 1.4.12 : le résultat ne doit pas dépendre de la police installée sur la machine.
 */
const WIDTHS = [390, 768, 1440];
const TABS = ["Sites", "Lieux et matières", "Documents exigés", "Sous-traitants", "Utilisateurs et rôles", "Journal d'audit"];
const TEXT_SPACING = ".tabs * { letter-spacing: .12em !important; word-spacing: .16em !important; }";

async function login(page: Page): Promise<void> {
  const a = account("TENANT_ADMIN");
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(a.workspace);
  await page.getByLabel("Adresse e-mail").fill(a.email);
  await page.getByLabel("Mot de passe").fill(a.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  // Menu principal replié aux petits formats : session vérifiée par la déconnexion.
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

/** Onglets dont une partie sort de la barre ou de l'écran, ou barre qui défile. */
async function truncated(page: Page): Promise<string[]> {
  return page.getByRole("navigation", { name: "Administration" }).evaluate((nav) => {
    const box = nav.getBoundingClientRect();
    const right = Math.min(box.right, document.documentElement.clientWidth);
    const problems = Array.from(nav.querySelectorAll("a"))
      .filter((a) => {
        const r = a.getBoundingClientRect();
        return r.left < box.left - 1 || r.right > right + 1 || r.bottom > box.bottom + 1;
      })
      .map((a) => `onglet tronqué : ${a.textContent}`);
    if (nav.scrollWidth > nav.clientWidth) problems.push(`barre défilante : ${nav.scrollWidth} > ${nav.clientWidth}`);
    return problems;
  });
}

for (const width of WIDTHS) {
  test(`onglets d'Administration entiers et utilisables au clavier à ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await login(page);
    await page.goto("/administration/sites");
    const nav = page.getByRole("navigation", { name: "Administration" });
    await expect(nav.getByRole("link")).toHaveText(TABS);
    expect.soft(await truncated(page), "police de la machine").toEqual([]);
    await page.addStyleTag({ content: TEXT_SPACING });
    expect.soft(await truncated(page), "espacement de texte WCAG 1.4.12").toEqual([]);

    // Clavier : ordre de tabulation, contour de focus, activation et onglet courant annoncé.
    await nav.getByRole("link", { name: TABS[0] }).focus();
    for (const name of TABS.slice(1)) {
      await page.keyboard.press("Tab");
      const tab = nav.getByRole("link", { name });
      await expect(tab).toBeFocused();
      expect(await tab.evaluate((el) => getComputedStyle(el).outlineStyle), `focus visible sur ${name}`).toBe("solid");
    }
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/administration\/journal$/);
    await expect(nav.getByRole("link", { name: "Journal d'audit" })).toHaveAttribute("aria-current", "page");
  });
}
