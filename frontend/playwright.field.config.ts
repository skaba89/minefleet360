import { defineConfig, devices } from "@playwright/test";

// Parcours terrain hors ligne sur le build de production (service worker actif) servi par `vite preview`,
// qui relaie /api vers l'API locale. Mêmes garde-fous que les E2E : pile locale et comptes fictifs seulement.
const apiUrl = process.env.MF_API_URL ?? "http://localhost:8000";
if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(apiUrl)) {
  throw new Error(`E2E refusés : MF_API_URL doit désigner une API locale (reçu ${apiUrl}).`);
}

export default defineConfig({
  testDir: "./e2e-field",
  // Dossier propre : les suites lancées ensuite en CI vident `test-results` et effaçaient la trace d'un échec.
  outputDir: "./test-results-field",
  fullyParallel: false,
  workers: 1,
  // Le parcours hors ligne dépend du timing du service worker (setOffline/retour réseau) :
  // deux flakes chromium cette semaine, tous deux verts au re-run. Retries bornés en CI
  // uniquement (local inchangé), trace retain-on-failure conservée pour le diagnostic.
  retries: process.env.CI ? 2 : 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://localhost:4173",
    locale: "fr-FR",
    timezoneId: "Africa/Conakry",
    trace: "retain-on-failure",
  },
  // Les émulations Android (Chrome mobile) et iPhone (WebKit) ne remplacent pas un essai sur appareil réel.
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "android", use: { ...devices["Pixel 7"] } },
    // Moteur de Safari (WebKit) : aucun parcours ne le couvrait avant l'essai iPhone réel du 17-12-2026.
    // Exclus sous WebKit : les parcours qui coupent une requête par `page.route` (réponse perdue, tablette partagée).
    // Dans la CI du 17-12 (PR #1043), la coupure n'a pas pris effet sous WebKit : le POST est arrivé au serveur
    // (201), donc le scénario testé n'a pas eu lieu. Ils restent joués sous Chromium et Android.
    {
      name: "iphone",
      use: { ...devices["iPhone 15"] },
      grepInvert: /réponse perdue|tablette partagée/,
    },
  ],
  webServer: {
    command: "npm run build && npx vite preview --host localhost --port 4173 --strictPort",
    url: "http://localhost:4173/connexion",
    reuseExistingServer: false,
    timeout: 120_000,
  },
});
