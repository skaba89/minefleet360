import type { Locator, Page } from "@playwright/test";

/**
 * Expurgation commune aux galeries (ui-gallery.spec.ts, e2e-demo/demo-gallery.spec.ts) : identifiants et
 * données personnelles masqués avant capture, même si les données sont fictives. Voir docs/qa/UI_GALLERY.md.
 */
export function redactions(page: Page): Locator[] {
  return [
    // Nom du compte connecté, initiale et code de l'espace de travail.
    page.locator(".user-name, .user-avatar, .sidebar-footer small"),
    page.locator('input[type="email"], input[type="tel"], input[type="password"], input[autocomplete="username"]'),
    page.locator('a[href^="mailto:"], a[href^="tel:"]'),
    // Tout texte qui affiche une adresse e-mail, un numéro de téléphone international ou un jeton JWT.
    page.getByText(/[\w.+-]+@[\w-]+\.[\w.-]+/),
    page.getByText(/\+[1-9]\d{7,14}\b/),
    page.getByText(/\beyJ[\w-]{10,}\./),
    // Noms des conducteurs (liens vers la fiche).
    page.locator('main a[href^="/conducteurs/"]'),
  ];
}
