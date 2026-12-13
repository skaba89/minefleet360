import { defineConfig, devices } from "@playwright/test";

// Galerie des écrans authentifiés (P09-D) : pile LOCALE chargée par `minefleet seed-fictif`, comptes fictifs
// lus dans MF_E2E_ACCOUNTS (jamais commités). Captures écrites dans artifacts/ui-gallery/ (ignoré par Git),
// publiées seulement comme artefact CI à rétention courte. Voir docs/qa/UI_GALLERY.md.
const apiUrl = process.env.MF_API_URL ?? "http://localhost:8000";
if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(apiUrl)) {
  throw new Error(`Galerie refusée : MF_API_URL doit désigner une API locale (reçu ${apiUrl}).`);
}
// Port du serveur Vite : 5173 par défaut (CI), modifiable localement pour ne pas gêner une autre pile.
const port = Number(process.env.MF_UI_GALLERY_PORT ?? "5173");
if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error(`MF_UI_GALLERY_PORT invalide : ${process.env.MF_UI_GALLERY_PORT}`);
}
// Navigateur déjà installé hors de Playwright (poste local uniquement) ; la CI utilise `playwright install`.
const executablePath = process.env.MF_PW_CHROMIUM_PATH || undefined;

export default defineConfig({
  testDir: "./e2e",
  testMatch: /ui-gallery\.spec\.ts$/,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${port}`,
    locale: "fr-FR",
    timezoneId: "Africa/Conakry",
    // Les traces contiendraient des jetons et des captures non expurgées : désactivées pour la galerie.
    trace: "off",
    screenshot: "off",
    video: "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], launchOptions: { executablePath } } }],
  webServer: {
    command: `npm run dev -- --port ${port}`,
    url: `http://localhost:${port}`,
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
