/**Galerie des écrans de la démonstration privée (FINAL99 phase 7) : jeu DEMO `minefleet demo seed`, comptes
EXCLUSIVEMENT fictifs, même expurgation que la galerie P09-D (e2e/gallery-mask.ts).

Sur demande seulement (MF_DEMO_GALLERY=1) : le job CI demo-journeys n'en est pas modifié.
Préalables (docs/qa/UI_GALLERY.md, section « Écrans de démonstration ») :
- `minefleet demo seed` (MF_DEMO_ACCOUNTS) puis `minefleet demo live-feed` assez longtemps pour qu'un engin
  rentre trop vite (alerte « Excès de vitesse ») ;
- `minefleet seed-fictif` (MF_E2E_ACCOUNTS) puis `minefleet seed-fictif-galerie` pour le seul écran Smart Wheel :
  les sociétés DEMO n'ont aucun capteur, et aucun capteur physique fictif n'est créé.
Images dans artifacts/demo-gallery/ (ignoré par Git) : jamais commitées ni publiées.
 */
import { mkdir, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { account } from "../e2e/fixtures";
import { redactions } from "../e2e/gallery-mask";
import { demo } from "./demo";

const destination = resolve("artifacts", "demo-gallery");

interface Login {
  workspace: string;
  email: string;
  password: string;
}

interface Item {
  slug: string;
  route: string;
  label: string;
  who: () => Login;
  /** Vérifie ce que la démonstration doit montrer, avant la mesure et la capture. */
  prepare?: (page: Page, notes: string[]) => Promise<void>;
  /** Réseau coupé pendant la capture : seules les erreurs de connexion du navigateur sont alors attendues. */
  offline?: boolean;
}

const demoLogin = (role: string): (() => Login) => () => {
  const a = demo(role);
  return { workspace: a.tenant, email: a.email, password: a.password };
};
const fictifLogin = (role: string): (() => Login) => () => {
  const a = account(role, "fictif-transport");
  return { workspace: a.workspace, email: a.email, password: a.password };
};

const ITEMS: readonly Item[] = [
  {
    slug: "gps-silhouettes", route: "/flotte-gps", label: "Flotte GPS — silhouettes d'engins", who: demoLogin("OPS_MANAGER"),
    prepare: async (page, notes) => {
      const icons = page.locator('.fleet-map button.fleet-marker svg use');
      await expect(icons.first()).toBeAttached({ timeout: 15_000 });
      const hrefs = await icons.evaluateAll((uses) => uses.map((u) => u.getAttribute("href") ?? ""));
      const kinds = [...new Set(hrefs.map((h) => h.split("#")[1]))].sort();
      notes.push(`${hrefs.length} marqueur(s), silhouettes : ${kinds.join(", ")}`);
      // Chaque marqueur est placé par MapLibre (position absolue) : sinon il suit le flux de la page et n'est plus
      // sur la position mesurée de l'engin.
      const positions = await page.locator(".fleet-map button.fleet-marker").evaluateAll((markers) => markers.map((m) => getComputedStyle(m).position));
      expect(new Set(positions)).toEqual(new Set(["absolute"]));
      await expect(page.getByText("émetteur simulé", { exact: false }).first()).toBeVisible();
    },
  },
  {
    slug: "alerte-exces-vitesse", route: "/flotte-gps/alertes", label: "Alertes GPS — excès de vitesse", who: demoLogin("OPS_MANAGER"),
    prepare: async (page, notes) => {
      await page.getByLabel("Type d'alerte").selectOption("OVERSPEED");
      const row = page.getByRole("row").filter({ hasText: "Excès de vitesse" }).first();
      await expect(row, "lancer `minefleet demo live-feed` avant la galerie").toBeVisible();
      await expect(row).toContainText(/DEMO-CAM-\d{3}/);
      await expect(row).toContainText(/km\/h au maximum pour 40(\.0)? km\/h autorisés/);
      // Espace DEMO : la limite affichée doit être signalée comme fictive, à côté de la valeur.
      await expect(row).toContainText("limite fictive (DEMO)");
      notes.push((await row.innerText()).replace(/\s+/g, " ").slice(0, 160));
    },
  },
  {
    slug: "tour-de-controle", route: "/tour-de-controle", label: "Tour de contrôle", who: demoLogin("OPS_MANAGER"),
    prepare: async (page, notes) => {
      await expect(page.getByText(/Excès de vitesse|OVERSPEED/).first()).toBeVisible({ timeout: 15_000 });
      notes.push("signal d'excès de vitesse présent");
    },
  },
  {
    slug: "rotations", route: "/indicateurs", label: "Temps de rotation par trajet", who: demoLogin("OPS_MANAGER"),
    prepare: async (page) => {
      const section = page.getByRole("region", { name: "Temps de rotation par trajet" });
      await expect(section).toBeVisible();
      await expect(section.getByRole("row").nth(1)).toBeVisible();
    },
  },
  {
    slug: "contrats", route: "/juridique", label: "Contrats fictifs (approbation simulée)", who: demoLogin("DIRECTION"),
    prepare: async (page) => {
      const row = page.getByRole("row").filter({ hasText: "DEMO-CT-" }).first();
      await expect(row).toContainText("approbation simulée");
      await expect(row).toContainText("APPROVED");
    },
  },
  {
    slug: "marges", route: "/couts", label: "Coûts, revenus et marges", who: demoLogin("FINANCE"),
    prepare: async (page) => {
      const section = page.getByRole("region", { name: "Revenus et marges" });
      await expect(section).toBeVisible();
      await expect(section.getByRole("table", { name: "Marge par site" }).getByRole("row").nth(1)).toBeVisible();
      await expect(section.getByRole("table", { name: "Revenus par contrat" })).toContainText("DEMO-CT-");
    },
  },
  {
    // Parcours sans passerelle IA : la passerelle est coupée par défaut, le texte est calculé par l'application.
    slug: "qualite-donnees-sans-ia", route: "/qualite-donnees", label: "Qualité des données — synthèse sans IA", who: demoLogin("OPS_MANAGER"),
    prepare: async (page) => {
      await page.getByRole("button", { name: "Rédiger une synthèse" }).click();
      const summary = page.getByRole("region", { name: "Synthèse" });
      await expect(summary).toContainText("Texte calculé par l'application, sans intelligence artificielle.");
    },
  },
  {
    // Réseau dégradé : connexion coupée après le chargement, la carte garde la dernière position connue.
    slug: "gps-hors-connexion", route: "/flotte-gps", label: "Flotte GPS — réseau coupé", who: demoLogin("OPS_MANAGER"), offline: true,
    prepare: async (page, notes) => {
      await expect(page.locator(".fleet-map button.fleet-marker").first()).toBeAttached({ timeout: 15_000 });
      await page.context().setOffline(true);
      await expect(page.getByText(/hors connexion : dernière position connue, non actualisée/)).toBeVisible();
      notes.push("connexion coupée : dernière position connue conservée");
    },
  },
  {
    // Capteurs SIMULATED de `seed-fictif-galerie` (société fictif-transport) : la revue reste vide, voulue.
    slug: "smart-wheel", route: "/iot", label: "Smart Wheel Safety — capteur simulé", who: fictifLogin("OPS_MANAGER"),
    prepare: async (page) => {
      const row = page.getByRole("row", { name: /SIMULE-TPMS-01/ });
      await expect(row, "exécuter `minefleet seed-fictif-galerie` avant la galerie").toContainText("Simulée");
      await row.getByRole("button", { name: "Voir l’historique" }).click();
      await expect(page.getByRole("region", { name: "Historique des mesures" }).getByRole("img", { name: "Pression (kPa)" })).toBeVisible();
      await expect(page.getByText("Aucun événement physique dans cet échantillon.")).toBeVisible();
    },
  },
];

const VIEWPORTS = [
  { name: "390", width: 390, height: 844, mobile: true },
  { name: "768", width: 768, height: 1024, mobile: true },
  { name: "1440", width: 1440, height: 900, mobile: false },
] as const;

async function login(page: Page, who: Login): Promise<void> {
  if (!/^(demo|fictif)-/.test(who.workspace)) {
    throw new Error("Capture refusée : seul un espace de travail DEMO ou fictif est autorisé.");
  }
  await page.context().clearCookies();
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(who.workspace);
  await page.getByLabel("Adresse e-mail").fill(who.email);
  await page.getByLabel("Mot de passe").fill(who.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

// Les traces contiendraient des jetons et des captures non expurgées : désactivées pour toute la galerie.
test.use({ trace: "off" });

for (const viewport of VIEWPORTS) {
  test.describe(`démonstration ${viewport.name} px`, () => {
    test.use({
      viewport: { width: viewport.width, height: viewport.height },
      deviceScaleFactor: 2,
      isMobile: viewport.mobile,
      hasTouch: viewport.mobile,
    });

    test(`écrans de démonstration à ${viewport.name} px`, async ({ page }) => {
      test.skip(process.env.MF_DEMO_GALLERY !== "1", "Galerie de démonstration sur demande (MF_DEMO_GALLERY=1).");
      test.setTimeout(ITEMS.length * 45_000);
      const consoleErrors: string[] = [];
      page.on("console", (msg) => { if (msg.type() === "error") consoleErrors.push(msg.text().slice(0, 300)); });
      page.on("pageerror", (err) => consoleErrors.push(`exception : ${err.message.slice(0, 300)}`));
      await mkdir(destination, { recursive: true });
      const findings: Record<string, unknown>[] = [];
      let current = "";
      try {
        for (const item of ITEMS) {
          await test.step(`${item.label} (${item.route})`, async () => {
            const who = item.who();
            if (current !== `${who.workspace}/${who.email}`) {
              await login(page, who);
              current = `${who.workspace}/${who.email}`;
            }
            consoleErrors.length = 0;
            await page.goto(item.route);
            await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
            await expect(page).not.toHaveURL(/\/connexion(?:\?|$)/);
            await expect(page.getByText("Page introuvable.")).toHaveCount(0);
            await expect(page.getByText("Vous n'avez pas accès à cette page.")).toHaveCount(0);
            const notes: string[] = [];
            if (item.prepare) await item.prepare(page, notes);
            if (!item.offline) await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
            const measures = await page.evaluate(() => ({
              h1: Array.from(document.querySelectorAll("h1")).find((el) => el.getBoundingClientRect().height > 0)?.textContent?.trim() ?? null,
              scrollWidth: document.documentElement.scrollWidth,
              innerWidth: window.innerWidth,
            }));
            const { violations } = await new AxeBuilder({ page })
              .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
              .analyze();
            const axe = violations.map((v) => ({
              id: v.id,
              impact: v.impact ?? null,
              nodes: v.nodes.length,
              targets: v.nodes.slice(0, 5).map((n) => `${n.target.join(" ")} ${n.failureSummary ?? ""}`.slice(0, 400)),
            }));
            const capture = `${item.slug}-${viewport.name}.png`;
            await page.screenshot({
              path: resolve(destination, capture),
              fullPage: true,
              animations: "disabled",
              mask: redactions(page),
              maskColor: "#1f2a3c",
            });
            await page.context().setOffline(false);
            const errors = consoleErrors.filter((m) => !(item.offline && /ERR_INTERNET_DISCONNECTED|Failed to fetch|NetworkError/.test(m)));
            findings.push({ ...measures, page: item.label, route: item.route, viewport: viewport.name, notes, axe, consoleErrors: errors, capture });
            expect.soft(measures.h1, `${item.route} : titre h1 absent`).not.toBeNull();
            expect.soft(measures.scrollWidth, `${item.route} à ${viewport.name} px : débordement horizontal`).toBeLessThanOrEqual(measures.innerWidth);
            expect.soft(errors, `${item.route} à ${viewport.name} px : erreurs de console`).toEqual([]);
            expect.soft(axe, `${item.route} à ${viewport.name} px : écarts axe WCAG 2.2 A/AA`).toEqual([]);
          });
        }
      } finally {
        await writeFile(resolve(destination, `report-${viewport.name}.json`), `${JSON.stringify(findings, null, 2)}\n`, "utf8");
      }
      expect(findings).toHaveLength(ITEMS.length);
    });
  });
}
