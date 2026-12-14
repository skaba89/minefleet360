/**Galerie des écrans authentifiés réels, à partir de comptes EXCLUSIVEMENT fictifs (P09-D).

Exécution manuelle : MF_UI_GALLERY=1 npx playwright test --config=playwright.gallery.config.ts
(également possible avec la configuration par défaut : MF_UI_GALLERY=1 npm run e2e -- ui-gallery.spec.ts).
En CI : job e2e-isolation, étape « UI gallery », artefact `ui-gallery-captures` (14 jours).
Les images restent dans artifacts/ui-gallery/ (ignoré par Git) : jamais commitées ni publiées sur un site.

Pour chaque écran et chaque format (390, 768, 1440 px), échecs réels : retour à la connexion, page introuvable,
titre h1 absent, débordement horizontal de la page, erreur de console, écart axe (WCAG 2.2 A/AA, aucune règle
désactivée). Mesures détaillées dans report-<format>.json et index.html. Voir docs/qa/UI_GALLERY.md.
 */
import { mkdir, readdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";

import { account, type Account } from "./fixtures";

const destination = resolve("artifacts", "ui-gallery");
const WORKSPACE = "fictif-transport";

interface GalleryItem {
  role: string;
  slug: string;
  route: string;
  label: string;
  /** Interaction réelle avant la mesure et la capture (filtre, formulaire ouvert, capteur sélectionné). */
  prepare?: (page: Page) => Promise<void>;
  /** État d'erreur voulu : seules les réponses portant ce statut sont attendues, toute autre erreur échoue. */
  expectedStatus?: number;
}

/**
 * Écrans demandés → route réelle du routeur (src/App.tsx). Aucune route inventée.
 * Rôle : celui qui détient réellement la permission de lecture de l'écran (TENANT_ADMIN n'a pas les lectures
 * d'exploitation et verrait « Vous n'avez pas accès à cette page. »), comme dans responsive.spec.ts.
 */
const PAGES: readonly GalleryItem[] = [
  { role: "OPS_MANAGER", slug: "accueil", route: "/", label: "Tableau de bord" },
  { role: "OPS_MANAGER", slug: "tour-de-controle", route: "/tour-de-controle", label: "Tour de contrôle" },
  { role: "OPS_MANAGER", slug: "vehicules", route: "/vehicules", label: "Flottes / Véhicules" },
  { role: "OPS_MANAGER", slug: "conducteurs", route: "/conducteurs", label: "Conducteurs" },
  { role: "OPS_MANAGER", slug: "gps", route: "/flotte-gps", label: "GPS — flotte en direct" },
  // Pas d'écran « Dispatching » distinct : la fonction est portée par Missions et Affectations.
  { role: "OPS_MANAGER", slug: "missions", route: "/missions", label: "Dispatching — Missions" },
  { role: "OPS_MANAGER", slug: "affectations", route: "/affectations", label: "Dispatching — Affectations" },
  { role: "OPS_MANAGER", slug: "maintenance", route: "/maintenance", label: "Maintenance préventive" },
  { role: "OPS_MANAGER", slug: "atelier", route: "/atelier", label: "Atelier (ordres de travail)" },
  { role: "OPS_MANAGER", slug: "carburant", route: "/carburant", label: "Carburant" },
  // Smart Wheel Safety et IoT partagent un seul écran réel (inventaire, historique, revue des roues).
  { role: "OPS_MANAGER", slug: "iot-smart-wheel", route: "/iot", label: "Smart Wheel Safety — IoT" },
  { role: "OPS_MANAGER", slug: "hse", route: "/hse", label: "HSE" },
  { role: "OPS_MANAGER", slug: "pieces", route: "/pieces", label: "Stocks / Pièces" },
  { role: "OPS_MANAGER", slug: "indicateurs", route: "/indicateurs", label: "Reporting / Indicateurs" },
  { role: "OPS_MANAGER", slug: "qualite-donnees", route: "/qualite-donnees", label: "Qualité des données" },
  { role: "OPS_MANAGER", slug: "pesees", route: "/pesees", label: "Pesées" },
  // États de l'interface, obtenus du serveur réel (aucune réponse simulée).
  {
    role: "OPS_MANAGER", slug: "comparaison-periodes", route: "/", label: "Tableau de bord — comparaison de périodes",
    prepare: async (page) => {
      const region = page.getByRole("region", { name: "Indicateurs sur la période" });
      await region.getByLabel("Comparer à la période précédente").check();
      await expect(region.locator(".evolution").first()).toBeVisible();
      await expect(region.getByText("Comparaison en cours…")).toHaveCount(0);
    },
  },
  {
    role: "OPS_MANAGER", slug: "etat-vide-vehicules", route: "/vehicules", label: "État vide — véhicules réformés",
    prepare: async (page) => {
      await page.locator(".filters").getByLabel("Statut").selectOption("RETIRED");
      await expect(page.locator(".empty-state")).toHaveText("Aucun élément à afficher.");
    },
  },
  {
    role: "OPS_MANAGER", slug: "etat-erreur-fiche", route: "/vehicules/00000000-0000-4000-8000-000000000000",
    label: "État d'erreur — fiche véhicule introuvable", expectedStatus: 404,
    prepare: async (page) => {
      await expect(page.getByRole("alert")).toContainText("Élément introuvable ou hors de votre périmètre.");
    },
  },
  {
    role: "OPS_MANAGER", slug: "formulaire-mission", route: "/missions", label: "Formulaire — nouvelle mission",
    prepare: async (page) => {
      await page.getByRole("button", { name: "Nouvelle mission" }).click();
      await expect(page.locator("main form")).toBeVisible();
    },
  },
  {
    // Capteurs de `minefleet seed-fictif-galerie` : provenance SIMULATED, affichée à l'écran.
    role: "OPS_MANAGER", slug: "smart-wheel-capteur-simule", route: "/iot",
    label: "Smart Wheel Safety — capteur simulé",
    prepare: async (page) => {
      const row = page.getByRole("row", { name: /SIMULE-TPMS-01/ });
      await expect(row, "exécuter `minefleet seed-fictif-galerie` avant la galerie").toContainText("Simulée");
      await row.getByRole("button", { name: "Voir l’historique" }).click();
      const history = page.getByRole("region", { name: "Historique des mesures" });
      await expect(history.getByRole("img", { name: "Pression (kPa)" })).toBeVisible();
      await expect(page.getByRole("region", { name: /SIMULE-TPMS-01/ })).toContainText("Origine : Simulée");
      // La revue ne retient que les mesures physiques : elle doit rester vide pour un capteur simulé.
      await expect(page.getByText("Aucun événement physique dans cet échantillon.")).toBeVisible();
    },
  },
  {
    // Passerelle simulée : aucun identifiant ne peut être émis, donc aucun secret ne peut être capturé.
    role: "OPS_MANAGER", slug: "iot-identifiants", route: "/iot", label: "Identifiants machine — passerelle simulée",
    prepare: async (page) => {
      await page.getByRole("row", { name: /SIMULE-PASSERELLE-01/ }).getByRole("button", { name: "Identifiants" }).click();
      const panel = page.getByRole("region", { name: /^Identifiants machine : SIMULE-PASSERELLE-01/ });
      await expect(panel.getByRole("note")).toContainText("Seule une passerelle physique en service");
    },
  },
  { role: "FINANCE", slug: "couts-rentabilite", route: "/couts", label: "Rentabilité / Coûts" },
  { role: "TENANT_ADMIN", slug: "abonnement", route: "/abonnement", label: "Abonnement" },
  { role: "TENANT_ADMIN", slug: "factures", route: "/factures", label: "Factures de l'abonnement" },
  { role: "TENANT_ADMIN", slug: "demarrage", route: "/demarrage", label: "Démarrage" },
  { role: "TENANT_ADMIN", slug: "administration", route: "/administration", label: "Administration" },
  { role: "TENANT_ADMIN", slug: "juridique", route: "/juridique", label: "Contrats & assurances" },
];

const VIEWPORTS = [
  { name: "390", width: 390, height: 844, mobile: true },
  { name: "768", width: 768, height: 1024, mobile: true },
  { name: "1440", width: 1440, height: 900, mobile: false },
] as const;

interface Finding {
  page: string;
  route: string;
  role: string;
  viewport: string;
  h1: string | null;
  scrollWidth: number;
  innerWidth: number;
  overflow: boolean;
  consoleErrors: string[];
  httpErrors: string[];
  axe: { id: string; impact: string | null; nodes: number; targets: string[] }[];
  capture: string;
}

/** Expurgation : identifiants et données personnelles masqués avant capture (données déjà fictives). */
function redactions(page: Page): Locator[] {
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

async function inspect(page: Page): Promise<{ h1: string | null; scrollWidth: number; innerWidth: number }> {
  return page.evaluate(() => {
    const h1 = Array.from(document.querySelectorAll("h1")).find((el) => el.getBoundingClientRect().height > 0);
    return {
      h1: h1 ? (h1.textContent ?? "").trim() : null,
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    };
  });
}

/** Message du navigateur pour la seule réponse en erreur voulue par l'écran « état d'erreur ». */
function isExpected(item: GalleryItem, message: string): boolean {
  return item.expectedStatus !== undefined
    && message.startsWith(`Failed to load resource: the server responded with a status of ${item.expectedStatus}`);
}

async function accessibility(page: Page): Promise<Finding["axe"]> {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  return violations.map((v) => ({
    id: v.id,
    impact: v.impact ?? null,
    nodes: v.nodes.length,
    targets: v.nodes.slice(0, 5).map((n) => n.target.join(" ")),
  }));
}

/** Connexion UI ; le menu principal est replié aux petits formats, d'où l'attente du bouton de déconnexion. */
async function login(page: Page, a: Account): Promise<void> {
  if (!a.workspace.startsWith("fictif-")) {
    throw new Error("Capture refusée : seul un espace de travail fictif est autorisé.");
  }
  await page.context().clearCookies();
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(a.workspace);
  await page.getByLabel("Adresse e-mail").fill(a.email);
  await page.getByLabel("Mot de passe").fill(a.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

const escapeHtml = (s: string) =>
  s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** Page d'index regroupant les rapports de tous les formats déjà produits. */
async function writeIndex(): Promise<void> {
  const files = (await readdir(destination)).filter((f) => /^report-\d+\.json$/.test(f)).sort((a, b) => parseInt(a.slice(7)) - parseInt(b.slice(7)));
  const findings: Finding[] = [];
  for (const file of files) findings.push(...(JSON.parse(await readFile(resolve(destination, file), "utf8")) as Finding[]));
  const cards = findings.map((f) => {
    const notes = [
      f.h1 ? `h1 « ${f.h1} »` : "h1 ABSENT",
      f.overflow ? `DÉBORDEMENT ${f.scrollWidth} > ${f.innerWidth}` : "sans débordement",
      `${f.consoleErrors.length} erreur(s) console`,
      `${f.axe.length} règle(s) axe en écart`,
    ].join(" · ");
    return `<article><h2>${escapeHtml(f.page)} — ${f.viewport} px</h2><p>${escapeHtml(f.route)} · ${escapeHtml(notes)}</p><a href="${f.capture}"><img loading="lazy" alt="${escapeHtml(f.page)} à ${f.viewport} px" src="${f.capture}"></a></article>`;
  }).join("\n");
  const html = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>MineFleet360 — Galerie interne (données fictives)</title><style>body{font:16px system-ui;background:#f4f6f9;color:#172337;max-width:1400px;margin:auto;padding:24px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px}article{background:white;border:1px solid #dae0e8;border-radius:12px;padding:16px}h2{margin:0;font-size:1.1rem}p{color:#526277}img{width:100%;height:auto;border-radius:6px}</style></head><body><h1>MineFleet360 — Interfaces réelles (usage interne)</h1><p>Captures sur des données fictives, champs identifiants masqués. Ne pas diffuser publiquement. Détail des écarts : report-*.json.</p><main>${cards}</main></body></html>`;
  await writeFile(resolve(destination, "index.html"), html, "utf8");
}

for (const viewport of VIEWPORTS) {
  test.describe(`format ${viewport.name} px`, () => {
    test.use({
      viewport: { width: viewport.width, height: viewport.height },
      deviceScaleFactor: 2,
      isMobile: viewport.mobile,
      hasTouch: viewport.mobile,
    });

    test(`galerie des écrans authentifiés à ${viewport.name} px`, async ({ page }) => {
      test.skip(process.env.MF_UI_GALLERY !== "1", "Galerie sur demande uniquement (MF_UI_GALLERY=1).");
      test.setTimeout(PAGES.length * 30_000);
      const consoleErrors: string[] = [];
      const httpErrors: string[] = [];
      page.on("console", (msg) => { if (msg.type() === "error") consoleErrors.push(msg.text().slice(0, 300)); });
      page.on("pageerror", (err) => consoleErrors.push(`exception : ${err.message.slice(0, 300)}`));
      // Réponses en erreur : chemin seul (sans paramètres), pour rattacher une erreur console à son appel.
      page.on("response", (resp) => {
        if (resp.status() >= 400) httpErrors.push(`HTTP ${resp.status()} ${new URL(resp.url()).pathname}`);
      });
      let current = "";
      await mkdir(destination, { recursive: true });
      const findings: Finding[] = [];
      try {
        for (const item of PAGES) {
          await test.step(`${item.label} (${item.route})`, async () => {
            if (current !== item.role) {
              await login(page, account(item.role, WORKSPACE));
              current = item.role;
            }
            consoleErrors.length = 0;
            httpErrors.length = 0;
            await page.goto(item.route);
            // Certaines pages s'actualisent en continu : réseau « au repos » attendu au plus 5 s.
            await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
            await page.locator("h1").first().waitFor({ timeout: 10_000 }).catch(() => undefined);
            // Garde-fous bloquants : session perdue ou route absente invalident toute la galerie.
            await expect(page).not.toHaveURL(/\/connexion(?:\?|$)/);
            // Le menu principal n'est rendu qu'une fois déplié aux petits formats : session vérifiée par la déconnexion.
            await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
            await expect(page.getByText("Page introuvable.")).toHaveCount(0);
            await expect(page.getByText("Vous n'avez pas accès à cette page.")).toHaveCount(0);
            if (item.prepare) {
              await item.prepare(page);
              await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
            }
            const measures = await inspect(page);
            const axe = await accessibility(page);
            const capture = `${item.slug}-${viewport.name}.png`;
            await page.screenshot({
              path: resolve(destination, capture),
              fullPage: true,
              animations: "disabled",
              mask: redactions(page),
              maskColor: "#1f2a3c",
            });
            const finding: Finding = {
              page: item.label,
              route: item.route,
              role: item.role,
              viewport: viewport.name,
              h1: measures.h1,
              scrollWidth: measures.scrollWidth,
              innerWidth: measures.innerWidth,
              overflow: measures.scrollWidth > measures.innerWidth,
              consoleErrors: consoleErrors.filter((message) => !isExpected(item, message)),
              httpErrors: [...new Set(httpErrors)],
              axe,
              capture,
            };
            findings.push(finding);
            // Échecs réels, relevés sans interrompre la galerie : chaque écran est mesuré et capturé.
            expect.soft(finding.h1, `${item.route} à ${viewport.name} px : titre h1 absent`).not.toBeNull();
            expect.soft(
              finding.scrollWidth,
              `${item.route} à ${viewport.name} px : débordement horizontal ${finding.scrollWidth} > ${finding.innerWidth}`,
            ).toBeLessThanOrEqual(finding.innerWidth);
            if (item.expectedStatus) {
              const others = finding.httpErrors.filter((e) => !e.startsWith(`HTTP ${item.expectedStatus} `));
              expect.soft(others, `${item.route} à ${viewport.name} px : erreurs HTTP inattendues`).toEqual([]);
              expect.soft(finding.httpErrors, `${item.route} : erreur serveur réelle attendue`).not.toEqual([]);
            }
            expect.soft(finding.consoleErrors, `${item.route} à ${viewport.name} px : erreurs de console`).toEqual([]);
            expect.soft(finding.axe, `${item.route} à ${viewport.name} px : écarts axe WCAG 2.2 A/AA`).toEqual([]);
          });
        }
      } finally {
        await writeFile(resolve(destination, `report-${viewport.name}.json`), `${JSON.stringify(findings, null, 2)}\n`, "utf8");
        await writeIndex();
      }
      expect(findings).toHaveLength(PAGES.length);
    });
  });
}
