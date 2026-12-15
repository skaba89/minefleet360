import { defineConfig, devices } from "@playwright/test";

// Parcours de démonstration : pile LOCALE chargée par `minefleet demo seed --profile qa`.
// Identifiants lus dans le fichier désigné par MF_DEMO_ACCOUNTS (sortie 600 du seed) : jamais commités.
// Lecture seule pour l'essentiel : les parcours vérifient que chaque écran affiche les données DEMO.
const apiUrl = process.env.MF_API_URL ?? "http://localhost:8000";
if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(apiUrl)) {
  throw new Error(`Parcours DEMO refusés : MF_API_URL doit désigner une API locale (reçu ${apiUrl}).`);
}
// Port du serveur Vite : 5173 par défaut (CI), modifiable localement pour ne pas gêner une autre pile.
const port = Number(process.env.MF_DEMO_PORT ?? "5173");
if (!Number.isInteger(port) || port < 1024 || port > 65535) {
  throw new Error(`MF_DEMO_PORT invalide : ${process.env.MF_DEMO_PORT}`);
}
// Navigateur déjà installé hors de Playwright (poste local uniquement) ; la CI utilise `playwright install`.
const executablePath = process.env.MF_PW_CHROMIUM_PATH || undefined;

export default defineConfig({
  testDir: "./e2e-demo",
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: `http://localhost:${port}`,
    locale: "fr-FR",
    timezoneId: "Africa/Conakry",
    trace: "retain-on-failure",
  },
  projects: [
    {
      name: "chromium",
      testIgnore: /saisies-demo\.spec\.ts$/,
      use: { ...devices["Desktop Chrome"], launchOptions: { executablePath } },
    },
    // Saisies de démonstration : elles modifient les données (mission reprise, pesée approuvée, OT clôturé).
    // Elles ne démarrent qu'après TOUS les parcours en lecture seule, qui vérifient l'état initial du jeu DEMO.
    {
      name: "saisies",
      testMatch: /saisies-demo\.spec\.ts$/,
      dependencies: ["chromium"],
      use: { ...devices["Desktop Chrome"], launchOptions: { executablePath } },
    },
  ],
  webServer: {
    command: `npm run dev -- --port ${port}`,
    url: `http://localhost:${port}`,
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
