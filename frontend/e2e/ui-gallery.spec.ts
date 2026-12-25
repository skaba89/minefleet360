/**Galerie des écrans authentifiés réels, à partir de comptes EXCLUSIVEMENT fictifs (P09-D).

Exécution manuelle : MF_UI_GALLERY=1 npx playwright test --config=playwright.gallery.config.ts
(également possible avec la configuration par défaut : MF_UI_GALLERY=1 npm run e2e -- ui-gallery.spec.ts).
En CI : job e2e-isolation, étape « UI gallery », artefact `ui-gallery-captures` (14 jours).
Les images restent dans artifacts/ui-gallery/ (ignoré par Git) : jamais commitées ni publiées sur un site.

Pour chaque écran et chaque format (390, 768, 1024, 1440, 1920 px ; P8-18 : toutes les routes du routeur), échecs réels : retour à la connexion, page introuvable,
titre h1 absent, débordement horizontal de la page, erreur de console, écart axe (WCAG 2.2 A/AA, aucune règle
désactivée). Mesures détaillées dans report-<format>.json et index.html. Voir docs/qa/UI_GALLERY.md.

P8-18 thème sombre : un sous-ensemble représentatif (DARK_PAGES : tableau de bord, véhicules, carte GPS, HSE, atelier,
formulaire, fenêtre de déconnexion hors ligne…) est rejoué aux mêmes 5 formats avec la préférence « Sombre » mémorisée
(clé minefleet-theme-v1), mêmes contrôles ; captures <écran>-sombre-<format>.png, rapports report-sombre-<format>.json.
 */
import { mkdir, readdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";

import { ENTERPRISE_THEME_STORAGE_KEY } from "../src/lib/enterpriseTheme";
import { account, apiLogin, dispatcherSite, platformAccount, preparePair, type Account } from "./fixtures";
import { redactions } from "./gallery-mask";

const destination = resolve("artifacts", "ui-gallery");
const WORKSPACE = "fictif-transport";
/** Espace où la galerie crée ses propres missions, ordres de travail, incidents, inspections et pneus. */
const DETAIL_WORKSPACE = "fictif-minier";
/** Au chargement, l'application tente de restaurer la session : 401 attendu sans cookie (aucune autre erreur admise). */
const ANONYMOUS_REFRESH = "HTTP 401 /api/v1/auth/refresh";
const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

interface GalleryItem {
  /** Rôle fictif ; « PUBLIC » = écran hors connexion, « PLATFORM_ADMIN » = compte plateforme de la base éphémère. */
  role: string;
  /** Espace fictif (fictif-transport par défaut). */
  workspace?: string;
  slug: string;
  route: string;
  label: string;
  /** Interaction réelle avant la mesure et la capture (filtre, formulaire ouvert, capteur sélectionné). */
  prepare?: (page: Page) => Promise<void>;
  /** État d'erreur voulu : seules les réponses portant ce statut sont attendues, toute autre erreur échoue. */
  expectedStatus?: number;
  /** Réponse en erreur tolérée (chemin exact) : sonde de session d'un visiteur non connecté. */
  toleratedHttp?: string;
  /** Fiche réelle : ouverte depuis la liste `route` par le premier lien dont l'adresse correspond. */
  detail?: RegExp;
  /** Route attrape-tout : la page « Page introuvable » est attendue. */
  notFound?: boolean;
  /** Masques supplémentaires (nom affiché en titre d'une fiche de personne). */
  mask?: (page: Page) => Locator[];
  /** Le navigateur est mis hors ligne par `prepare` : seuls les échecs réseau de cette coupure sont admis en console. */
  offline?: boolean;
}

/**
 * Écrans demandés → route réelle du routeur (src/App.tsx). Aucune route inventée.
 * Rôle : celui qui détient réellement la permission de lecture de l'écran (TENANT_ADMIN n'a pas les lectures
 * d'exploitation et verrait « Vous n'avez pas accès à cette page. »), comme dans responsive.spec.ts.
 */
const PAGES: readonly GalleryItem[] = [
  // P8-18 : écrans publics, mesurés avant toute connexion (aucun jeton dans l'adresse).
  { role: "PUBLIC", toleratedHttp: ANONYMOUS_REFRESH, slug: "connexion", route: "/connexion", label: "Connexion" },
  { role: "PUBLIC", toleratedHttp: ANONYMOUS_REFRESH, slug: "mot-de-passe-oublie", route: "/mot-de-passe-oublie", label: "Mot de passe oublié" },
  { role: "PUBLIC", toleratedHttp: ANONYMOUS_REFRESH, slug: "activation-sans-jeton", route: "/activation", label: "Activation — lien incomplet" },
  {
    role: "PUBLIC", toleratedHttp: ANONYMOUS_REFRESH, slug: "reinitialisation-sans-jeton", route: "/reinitialisation",
    label: "Réinitialisation — lien incomplet",
  },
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
  // P11-20 : routes ajoutées au routeur depuis la galerie P8-18 (lecture supervision.* d'OPS_MANAGER).
  { role: "OPS_MANAGER", slug: "cockpits", route: "/cockpits", label: "Cockpits de direction" },
  { role: "OPS_MANAGER", slug: "rapports", route: "/rapports", label: "Rapports périodiques" },
  // P12-07 / P12-08 : copilote (registre fermé, réponse calculée) et centre de pilotage IA (lecture seule).
  { role: "OPS_MANAGER", slug: "copilote", route: "/copilote", label: "Copilote" },
  {
    role: "OPS_MANAGER", slug: "copilote-reponse", route: "/copilote", label: "Copilote — réponse calculée",
    prepare: async (page) => {
      await page.getByLabel("Question").selectOption("HSE_FOLLOW_UP");
      await expect(page.locator("article[data-status]")).toBeVisible();
    },
  },
  { role: "OPS_MANAGER", slug: "pesees", route: "/pesees", label: "Pesées" },
  // P8-18 : routes du routeur absentes de la galerie P09-D.
  { role: "OPS_MANAGER", slug: "gps-zones", route: "/flotte-gps/zones", label: "Zones GPS" },
  { role: "OPS_MANAGER", slug: "gps-alertes", route: "/flotte-gps/alertes", label: "Alertes GPS" },
  { role: "OPS_MANAGER", slug: "mon-suivi", route: "/mon-suivi", label: "Mon partage GPS" },
  { role: "OPS_MANAGER", slug: "echeances", route: "/vehicules/echeances", label: "Échéances documents" },
  { role: "OPS_MANAGER", slug: "fiabilite", route: "/atelier/fiabilite", label: "Fiabilité parc" },
  { role: "OPS_MANAGER", slug: "pneus", route: "/pneus", label: "Pneus" },
  { role: "OPS_MANAGER", slug: "hse-inspections", route: "/hse/inspections", label: "Inspections HSE" },
  { role: "OPS_MANAGER", slug: "revue-miniere", route: "/mine", label: "Revue minière" },
  { role: "OPS_MANAGER", slug: "objectifs-sites", route: "/objectifs-sites", label: "Objectifs par site" },
  { role: "OPS_MANAGER", slug: "mes-saisies", route: "/mes-saisies", label: "Mes saisies hors ligne" },
  { role: "OPS_MANAGER", slug: "securite", route: "/mon-compte/securite", label: "Mon compte — sécurité" },
  { role: "OPS_MANAGER", slug: "sessions", route: "/mon-compte/sessions", label: "Mon compte — sessions" },
  {
    role: "OPS_MANAGER", slug: "page-introuvable", route: "/adresse-inexistante-galerie", label: "Page introuvable",
    notFound: true,
  },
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
  { role: "TENANT_ADMIN", slug: "pilotage-ia", route: "/pilotage-ia", label: "Pilotage IA" },
  { role: "TENANT_ADMIN", slug: "factures", route: "/factures", label: "Factures de l'abonnement" },
  { role: "TENANT_ADMIN", slug: "demarrage", route: "/demarrage", label: "Démarrage" },
  { role: "TENANT_ADMIN", slug: "administration", route: "/administration", label: "Administration" },
  { role: "TENANT_ADMIN", slug: "juridique", route: "/juridique", label: "Contrats & assurances" },
  { role: "TENANT_ADMIN", slug: "admin-sites", route: "/administration/sites", label: "Administration — sites" },
  {
    role: "TENANT_ADMIN", slug: "admin-utilisateurs", route: "/administration/utilisateurs",
    label: "Administration — utilisateurs",
  },
  { role: "TENANT_ADMIN", slug: "admin-journal", route: "/administration/journal", label: "Administration — journal" },
  {
    role: "TENANT_ADMIN", slug: "admin-lieux-matieres", route: "/administration/lieux-matieres",
    label: "Administration — lieux et matières",
  },
  {
    role: "TENANT_ADMIN", slug: "admin-documents-exiges", route: "/administration/documents-exiges",
    label: "Administration — documents exigés",
  },
  {
    role: "TENANT_ADMIN", slug: "admin-sous-traitants", route: "/administration/sous-traitants",
    label: "Administration — sous-traitants",
  },
  { role: "HSE", slug: "hse-checklists", route: "/hse/checklists", label: "Checklists HSE" },
  // Fiches réelles (premier élément de chaque liste), dans l'espace où les parcours CI créent les données.
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-vehicule", route: "/vehicules",
    label: "Fiche véhicule", detail: new RegExp(`^/vehicules/${UUID}$`),
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-conducteur", route: "/conducteurs",
    label: "Fiche conducteur", detail: new RegExp(`^/conducteurs/${UUID}$`),
    mask: (page) => [page.locator("main h1")],
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-mission", route: "/missions",
    label: "Fiche mission", detail: new RegExp(`^/missions/${UUID}$`),
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-ordre-travail", route: "/atelier",
    label: "Ordre de travail", detail: new RegExp(`^/atelier/${UUID}$`),
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-incident-hse", route: "/hse",
    label: "Incident HSE", detail: new RegExp(`^/hse/${UUID}$`),
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-inspection-hse", route: "/hse/inspections",
    label: "Inspection HSE", detail: new RegExp(`^/hse/inspections/${UUID}$`),
  },
  {
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "fiche-pneu", route: "/pneus",
    label: "Fiche pneu", detail: new RegExp(`^/pneus/${UUID}$`),
  },
  // Console plateforme : compte PLATFORM_ADMIN de la base éphémère (MF_PLATFORM_ACCOUNT), API locale imposée
  // par la configuration ; les sociétés affichées sont celles du seed fictif et des parcours CI.
  { role: "PLATFORM_ADMIN", slug: "plateforme-societes", route: "/plateforme/societes", label: "Plateforme — sociétés" },
  {
    role: "PLATFORM_ADMIN", slug: "plateforme-nouvelle-societe", route: "/plateforme/nouvelle-societe",
    label: "Plateforme — nouvelle société",
  },
  { role: "PLATFORM_ADMIN", slug: "plateforme-plans", route: "/plateforme/plans", label: "Plateforme — plans SaaS" },
  {
    role: "PLATFORM_ADMIN", slug: "plateforme-abonnements", route: "/plateforme/abonnements",
    label: "Plateforme — abonnements",
  },
  {
    role: "PLATFORM_ADMIN", slug: "plateforme-facturation", route: "/plateforme/facturation",
    label: "Plateforme — facturation",
  },
  { role: "PLATFORM_ADMIN", slug: "plateforme-support", route: "/plateforme/support", label: "Plateforme — support" },
  { role: "PLATFORM_ADMIN", slug: "plateforme-etat", route: "/plateforme/etat", label: "Plateforme — état des services" },
];

/**
 * P8-18 thème sombre : écrans rejoués avec la préférence « Sombre ». Sous-ensemble représentatif (cadre, tableaux,
 * graphiques, carte GPS et ses marqueurs, formulaires, badges d'état, état d'erreur, fiche) ; ordre de PAGES conservé
 * pour ne se reconnecter qu'au changement de compte.
 */
const DARK_SLUGS = new Set([
  // P11-20 : pages publiques (mesurées avant connexion, en tête de liste), cockpits, rapports, qualité des données.
  "connexion", "mot-de-passe-oublie", "qualite-donnees", "cockpits", "rapports",
  // P12-07 / P12-08.
  "copilote-reponse", "pilotage-ia",
  "accueil", "tour-de-controle", "vehicules", "gps", "gps-zones", "atelier", "carburant", "hse", "indicateurs",
  "formulaire-mission", "etat-erreur-fiche", "smart-wheel-capteur-simule", "admin-utilisateurs", "fiche-ordre-travail",
]);
const DARK_PAGES: readonly GalleryItem[] = [
  ...PAGES.filter((item) => DARK_SLUGS.has(item.slug)),
  {
    // Fenêtre de déconnexion (seule fenêtre modale de l'application) et état hors ligne : un brouillon local fictif
    // est conservé sur l'appareil, puis le réseau est coupé. Rien n'est envoyé au serveur ; le contexte du test
    // (et son stockage local) disparaît à la fin. Toujours en dernier : la page reste hors ligne.
    role: "OPS_MANAGER", workspace: DETAIL_WORKSPACE, slug: "dialogue-deconnexion-hors-ligne", route: "/atelier",
    label: "Fenêtre de déconnexion — hors ligne, brouillon local", detail: new RegExp(`^/atelier/${UUID}$`), offline: true,
    prepare: async (page) => {
      await page.getByLabel("Note brouillon", { exact: true }).fill("Note fictive de galerie, conservée sur l'appareil.", { timeout: 10_000 });
      await page.getByRole("button", { name: "Conserver sur cet appareil" }).click({ timeout: 10_000 });
      await expect(page.getByRole("button", { name: "Supprimer ce brouillon" }).first()).toBeVisible();
      await page.context().setOffline(true);
      await expect(page.locator(".offline-notice")).toBeVisible();
      // Délai explicite : un bouton recouvert échoue en 10 s au lieu de bloquer la galerie jusqu'au délai du test.
      await page.getByRole("button", { name: "Se déconnecter" }).click({ timeout: 10_000 });
      const dialog = page.getByRole("alertdialog", { name: "Se déconnecter de cet appareil ?" });
      await expect(dialog).toBeVisible();
      await expect(dialog).toContainText("brouillon");
    },
  },
];

/** P9-24 : hauteur maximale de la barre du haut à 390 px (trois rangées de 44 px ; environ 210 px avant P9-24). */
const MOBILE_HEADER_MAX = 170;

// Densité 2 aux formats tactiles, 1 au-delà (poids de l'artefact : ~330 captures pleine page).
const VIEWPORTS = [
  { name: "390", width: 390, height: 844, mobile: true, scale: 2 },
  { name: "768", width: 768, height: 1024, mobile: true, scale: 2 },
  { name: "1024", width: 1024, height: 768, mobile: false, scale: 1 },
  { name: "1440", width: 1440, height: 900, mobile: false, scale: 1 },
  { name: "1920", width: 1920, height: 1080, mobile: false, scale: 1 },
] as const;

interface Finding {
  page: string;
  /** P8-18 : thème de la capture. */
  theme: Theme;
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
  /** Indicatif (P8-18, n'échoue pas) : commandes visibles de moins de 44 px de haut aux formats tactiles. */
  smallTargets: string[];
  /** Indicatif (P8-18, n'échoue pas) : textes coupés (contenu plus large que la boîte, débordement masqué). */
  clipped: string[];
  capture: string;
}

interface Measures {
  h1: string | null;
  scrollWidth: number;
  innerWidth: number;
  smallTargets: string[];
  clipped: string[];
}

async function inspect(page: Page, touch: boolean): Promise<Measures> {
  return page.evaluate((touch) => {
    const h1 = Array.from(document.querySelectorAll("h1")).find((el) => el.getBoundingClientRect().height > 0);
    const describe = (el: Element) =>
      `${el.tagName.toLowerCase()}.${(el.getAttribute("class") ?? "").split(" ")[0]} « ${(el.textContent ?? el.getAttribute("aria-label") ?? "").trim().slice(0, 40)} »`;
    const visible = (el: Element) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
    };
    const smallTargets = touch
      ? Array.from(document.querySelectorAll("main button, main select, main input:not([type=checkbox]):not([type=radio]):not([type=hidden]):not([type=file]), main textarea"))
        .filter((el) => visible(el) && el.getBoundingClientRect().height < 44)
        .map((el) => `${describe(el)} (${Math.round(el.getBoundingClientRect().height)} px)`)
      : [];
    const clipped = Array.from(document.querySelectorAll("main *"))
      .filter((el) => {
        // Textes réservés aux lecteurs d'écran (boîte de 1 px) : coupés par construction.
        if (el.getBoundingClientRect().width <= 1) return false;
        if (!visible(el) || el.children.length > 0 || !(el.textContent ?? "").trim()) return false;
        const style = getComputedStyle(el);
        return ["hidden", "clip"].includes(style.overflowX) && el.scrollWidth > el.clientWidth + 1;
      })
      .map(describe);
    return {
      h1: h1 ? (h1.textContent ?? "").trim() : null,
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
      smallTargets: smallTargets.slice(0, 15),
      clipped: clipped.slice(0, 15),
    };
  }, touch);
}

type Theme = "clair" | "sombre";

/** Échec réseau d'une requête lancée pendant la coupure voulue (item `offline`) ; toute autre erreur reste bloquante. */
const OFFLINE_FAILURE = /net::ERR_INTERNET_DISCONNECTED/;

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

/** Compte plateforme de la base éphémère ; refusé si l'API n'est pas locale (garde-fou de la configuration). */
async function loginPlatform(page: Page): Promise<void> {
  if (!/^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(process.env.MF_API_URL ?? "http://localhost:8000")) {
    throw new Error("Capture plateforme refusée : API non locale.");
  }
  const { email, password } = platformAccount();
  await page.context().clearCookies();
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill("mf-platform");
  await page.getByLabel("Adresse e-mail").fill(email);
  await page.getByLabel("Mot de passe").fill(password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

const escapeHtml = (s: string) =>
  s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** Page d'index regroupant les rapports de tous les formats déjà produits. */
async function writeIndex(): Promise<void> {
  // Thème clair d'abord, puis sombre (P8-18), chaque thème par largeur croissante.
  const order = (f: string) => (f.includes("sombre") ? 10_000 : 0) + parseInt(f.replace(/\D+/g, ""), 10);
  const files = (await readdir(destination)).filter((f) => /^report-(sombre-)?\d+\.json$/.test(f)).sort((a, b) => order(a) - order(b));
  const findings: Finding[] = [];
  for (const file of files) findings.push(...(JSON.parse(await readFile(resolve(destination, file), "utf8")) as Finding[]));
  const cards = findings.map((f) => {
    const notes = [
      f.h1 ? `h1 « ${f.h1} »` : "h1 ABSENT",
      f.overflow ? `DÉBORDEMENT ${f.scrollWidth} > ${f.innerWidth}` : "sans débordement",
      `${f.consoleErrors.length} erreur(s) console`,
      `${f.axe.length} règle(s) axe en écart`,
      `${f.smallTargets.length} cible(s) < 44 px`,
      `${f.clipped.length} texte(s) coupé(s)`,
    ].join(" · ");
    return `<article><h2>${escapeHtml(f.page)} — ${f.viewport} px${f.theme === "sombre" ? " — thème sombre" : ""}</h2><p>${escapeHtml(f.route)} · ${escapeHtml(notes)}</p><a href="${f.capture}"><img loading="lazy" alt="${escapeHtml(f.page)} à ${f.viewport} px" src="${f.capture}"></a></article>`;
  }).join("\n");
  const html = `<!doctype html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><title>MineFleet360 — Galerie interne (données fictives)</title><style>body{font:16px system-ui;background:#f4f6f9;color:#172337;max-width:1400px;margin:auto;padding:24px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(290px,1fr));gap:18px}article{background:white;border:1px solid #dae0e8;border-radius:12px;padding:16px}h2{margin:0;font-size:1.1rem}p{color:#526277}img{width:100%;height:auto;border-radius:6px}</style></head><body><h1>MineFleet360 — Interfaces réelles (usage interne)</h1><p>Captures sur des données fictives, champs identifiants masqués. Ne pas diffuser publiquement. Détail des écarts : report-*.json.</p><main>${cards}</main></body></html>`;
  await writeFile(resolve(destination, "index.html"), html, "utf8");
}

type Viewport = (typeof VIEWPORTS)[number];

/** Parcourt `items` au format `viewport` dans le thème donné : mesures, axe, capture et rapport. */
async function runGallery(page: Page, viewport: Viewport, items: readonly GalleryItem[], theme: Theme): Promise<void> {
  const suffix = theme === "sombre" ? "sombre-" : "";
  if (theme === "sombre") {
    // Préférence mémorisée avant tout chargement : le cadre est sombre dès le premier rendu (aucun clic requis).
    await page.addInitScript(([key]) => localStorage.setItem(key!, "dark"), [ENTERPRISE_THEME_STORAGE_KEY]);
  }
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
    for (const item of items) {
      await test.step(`${item.label} (${item.route})`, async () => {
        const session = `${item.role}@${item.workspace ?? WORKSPACE}`;
        if (current !== session && item.role !== "PUBLIC") {
          if (item.role === "PLATFORM_ADMIN") await loginPlatform(page);
          else await login(page, account(item.role, item.workspace ?? WORKSPACE));
          current = session;
        }
        consoleErrors.length = 0;
        httpErrors.length = 0;
        await page.goto(item.route);
        // Certaines pages s'actualisent en continu : réseau « au repos » attendu au plus 5 s.
        await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
        await page.locator("h1").first().waitFor({ timeout: 10_000 }).catch(() => undefined);
        let route = item.route;
        if (item.role !== "PUBLIC") {
          // Garde-fous bloquants : session perdue ou route absente invalident toute la galerie.
          await expect(page).not.toHaveURL(/\/connexion(?:\?|$)/);
          // Le menu principal n'est rendu qu'une fois déplié aux petits formats : session vérifiée par la déconnexion.
          await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
          await expect(page.getByText("Page introuvable.")).toHaveCount(0);
          await expect(page.getByText("Vous n'avez pas accès à cette page.")).toHaveCount(0);
          if (item.notFound) await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toBeVisible();
          else await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toHaveCount(0);
          // P8-18 : le thème demandé est réellement appliqué au cadre et à <html>.
          const expected = theme === "sombre" ? "dark" : "light";
          await expect(page.locator(".shell")).toHaveAttribute("data-enterprise-theme", expected);
          await expect(page.locator("html")).toHaveAttribute("data-enterprise-theme", expected);
          // P9-24 (bloquants, relevés sans interrompre la galerie) : en-tête compact au format téléphone, pas
          // d'initiale seule sans le nom du compte, pas de sélecteur de site sans effet en console plateforme.
          if (viewport.width <= 420) {
            const header = await page.locator(".topbar").boundingBox();
            expect.soft(header?.height ?? Infinity, `${item.route} à ${viewport.name} px : en-tête mobile trop haut`)
              .toBeLessThanOrEqual(MOBILE_HEADER_MAX);
          }
          const lonelyAvatar = await page.locator(".topbar").evaluate((bar) => {
            const shown = (el: Element | null) => el !== null && el.getBoundingClientRect().width > 0;
            return shown(bar.querySelector(".user-avatar")) && !shown(bar.querySelector(".user-name"));
          });
          expect.soft(lonelyAvatar, `${item.route} à ${viewport.name} px : initiale affichée sans le nom du compte`).toBe(false);
          if (item.role === "PLATFORM_ADMIN") {
            await expect.soft(page.locator(".site-picker"), `${item.route} : sélecteur de site sans effet`).toHaveCount(0);
          }
        } else if (theme === "sombre") {
          // P11-20 : préférence sombre posée sur <html> dès le démarrage, avant toute connexion.
          await expect(page.locator("html")).toHaveAttribute("data-enterprise-theme", "dark");
        } else {
          await expect(page.locator("html")).not.toHaveAttribute("data-enterprise-theme", "dark");
        }
        if (item.detail) {
          // Fiche réelle : premier lien de la liste vers une fiche (aucun identifiant inventé).
          const pattern = item.detail;
          await expect.poll(
            () => page.locator("main a[href]").evaluateAll(
              (links, source) => links.map((a) => a.getAttribute("href") ?? "").find((h) => new RegExp(source).test(h)) ?? null,
              pattern.source,
            ),
            { message: `aucune fiche à ouvrir depuis ${item.route}`, timeout: 10_000 },
          ).not.toBeNull();
          const href = await page.locator("main a[href]").evaluateAll(
            (links, source) => links.map((a) => a.getAttribute("href") ?? "").find((h) => new RegExp(source).test(h))!,
            pattern.source,
          );
          route = href.replace(new RegExp(UUID), ":id");
          consoleErrors.length = 0;
          httpErrors.length = 0;
          await page.goto(href);
          await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
          await page.locator("h1").first().waitFor({ timeout: 10_000 }).catch(() => undefined);
          await expect(page.getByText("Vous n'avez pas accès à cette page.")).toHaveCount(0);
          await expect(page.getByRole("heading", { level: 1, name: "Page introuvable" })).toHaveCount(0);
        }
        if (item.prepare) {
          await item.prepare(page);
          await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
        }
        const measures = await inspect(page, viewport.mobile);
        const axe = await accessibility(page);
        const capture = `${item.slug}-${suffix}${viewport.name}.png`;
        await page.screenshot({
          path: resolve(destination, capture),
          fullPage: true,
          animations: "disabled",
          mask: [...redactions(page), ...(item.mask?.(page) ?? [])],
          maskColor: "#1f2a3c",
        });
        const finding: Finding = {
          page: item.label,
          theme,
          route,
          role: item.workspace ? `${item.role} (${item.workspace})` : item.role,
          viewport: viewport.name,
          h1: measures.h1,
          scrollWidth: measures.scrollWidth,
          innerWidth: measures.innerWidth,
          overflow: measures.scrollWidth > measures.innerWidth,
          consoleErrors: consoleErrors.filter((message) => !isExpected(item, message)
            && !(item.offline && OFFLINE_FAILURE.test(message))
            && !(item.toleratedHttp && message.startsWith("Failed to load resource: the server responded with a status of 401")
              && httpErrors.every((e) => e === item.toleratedHttp))),
          httpErrors: [...new Set(httpErrors)],
          axe,
          smallTargets: measures.smallTargets,
          clipped: measures.clipped,
          capture,
        };
        findings.push(finding);
        // Échecs réels, relevés sans interrompre la galerie : chaque écran est mesuré et capturé.
        expect.soft(finding.h1, `${route} à ${viewport.name} px : titre h1 absent`).not.toBeNull();
        expect.soft(
          finding.scrollWidth,
          `${route} à ${viewport.name} px : débordement horizontal ${finding.scrollWidth} > ${finding.innerWidth}`,
        ).toBeLessThanOrEqual(finding.innerWidth);
        if (item.expectedStatus) {
          const others = finding.httpErrors.filter((e) => !e.startsWith(`HTTP ${item.expectedStatus} `));
          expect.soft(others, `${route} à ${viewport.name} px : erreurs HTTP inattendues`).toEqual([]);
          expect.soft(finding.httpErrors, `${item.route} : erreur serveur réelle attendue`).not.toEqual([]);
        }
        expect.soft(finding.consoleErrors, `${route} à ${viewport.name} px : erreurs de console`).toEqual([]);
        expect.soft(finding.axe, `${route} à ${viewport.name} px : écarts axe WCAG 2.2 A/AA`).toEqual([]);
      });
    }
  } finally {
    await writeFile(resolve(destination, `report-${suffix}${viewport.name}.json`), `${JSON.stringify(findings, null, 2)}\n`, "utf8");
    await writeIndex();
  }
  expect(findings).toHaveLength(items.length);
}

/**
 * P13-01, P14-02 : la galerie crée elle-même, par l'API, chaque fiche qu'elle ouvre (valeurs
 * fictives uniques) dans l'espace des fiches. Avant, `/missions` et `/atelier` (filtre « ouvertes » par défaut)
 * dépendaient des données laissées par les autres parcours CI ; aucun seed n'en crée. Si ces parcours avaient
 * tout clôturé, la galerie échouait (« aucune fiche à ouvrir », run 50481442687).
 */
async function prepareOpenDetailRecords(request: APIRequestContext): Promise<void> {
  const post = async (url: string, headers: Record<string, string>, data: unknown) => {
    const resp = await request.post(url, { headers, data });
    expect(resp.ok(), `${url} : ${await resp.text()}`).toBeTruthy();
    return resp.json();
  };
  const dispatcher = account("DISPATCHER", DETAIL_WORKSPACE);
  const dispatcherHeaders = await apiLogin(request, dispatcher);
  const site = await dispatcherSite(request, dispatcherHeaders);
  const admin = await apiLogin(request, account("TENANT_ADMIN", DETAIL_WORKSPACE));
  const ops = await apiLogin(request, account("OPS_MANAGER", DETAIL_WORKSPACE));
  const suffix = Math.random().toString(36).slice(2, 7).toUpperCase();
  const place = (code: string, kind: string) =>
    post("/api/v1/site-locations", admin, { site_id: site, code, name: `Lieu galerie ${code}`, kind });
  const origin = await place(`GCH${suffix}`, "LOADING_POINT");
  const destination = await place(`GDE${suffix}`, "DUMP_POINT");
  const material = await post("/api/v1/materials", admin, { code: `GM${suffix}`, name: `Matériau galerie ${suffix}` });
  const pair = await preparePair(request, DETAIL_WORKSPACE, site, { eligible: true });
  const vehicle = (
    await (await request.get("/api/v1/vehicles", { headers: ops, params: { fleet_number: pair.fleetNumber } })).json()
  ).items[0];
  const driver = (
    await (await request.get("/api/v1/drivers", { headers: ops, params: { q: pair.driverOption.split(" — ")[1]! } })).json()
  ).items[0];
  const assignment = await post("/api/v1/vehicle-assignments", ops, {
    vehicle_id: vehicle.vehicle_id,
    driver_id: driver.driver_id,
    valid_from: new Date().toISOString(),
  });
  // Mission planifiée, laissée ouverte : la liste par défaut l'affiche.
  await post("/api/v1/missions", ops, {
    vehicle_assignment_id: assignment.vehicle_assignment_id,
    origin_location_id: origin.site_location_id,
    destination_location_id: destination.site_location_id,
    material_id: material.material_id,
    planned_start: new Date().toISOString(),
  });
  // Ordre de travail signalé, non immobilisant, laissé ouvert.
  await post("/api/v1/work-orders", dispatcherHeaders, {
    vehicle_id: vehicle.vehicle_id,
    symptom_code: "ENGINE",
    priority: "LOW",
    immobilize: false,
  });
  // P14-02 : la galerie tourne sur sa propre base ; incident, inspection et pneu ne viennent plus des autres parcours.
  const hse = await apiLogin(request, account("HSE", DETAIL_WORKSPACE));
  await post("/api/v1/hse/incidents", hse, {
    site_id: site,
    category: "NEAR_MISS",
    severity: "LOW",
    title: `Presque-accident galerie ${suffix}`,
    description: "Situation fictive créée pour ouvrir une fiche incident dans la galerie.",
    occurred_at: new Date().toISOString(),
  });
  const template = await post("/api/v1/hse/checklist-templates", hse, {
    code: `GAL-${suffix}`,
    name: `Prise de poste galerie ${suffix}`,
    target_type: "PRE_SHIFT",
    items: [{ key: "epi", label: "EPI portés (casque, gilet, chaussures)", critical: true }],
  });
  await post("/api/v1/hse/inspections", dispatcherHeaders, {
    site_id: site,
    hse_checklist_template_id: template.hse_checklist_template_id,
    performed_at: new Date().toISOString(),
    answers: [{ item_key: "epi", result: "COMPLIANT" }],
  });
  await post("/api/v1/tyres", await apiLogin(request, account("WORKSHOP_CHIEF", DETAIL_WORKSPACE)), {
    site_id: site,
    serial_number: `SN-GAL-${suffix}`,
    brand: "MarqueFictive",
    model: "Minier galerie",
    size: "27.00R49",
    category: "ALL_POSITION",
    initial_tread_mm: "80",
    scrap_tread_mm: "10",
  });
}

test.beforeAll(async ({ request }) => {
  if (process.env.MF_UI_GALLERY !== "1") return;
  await prepareOpenDetailRecords(request);
});

const useViewport = (viewport: Viewport) => test.use({
  viewport: { width: viewport.width, height: viewport.height },
  deviceScaleFactor: viewport.scale,
  isMobile: viewport.mobile,
  hasTouch: viewport.mobile,
});

for (const viewport of VIEWPORTS) {
  test.describe(`format ${viewport.name} px`, () => {
    useViewport(viewport);

    test(`galerie des écrans authentifiés à ${viewport.name} px`, async ({ page }) => {
      test.skip(process.env.MF_UI_GALLERY !== "1", "Galerie sur demande uniquement (MF_UI_GALLERY=1).");
      test.setTimeout(PAGES.length * 30_000);
      await runGallery(page, viewport, PAGES, "clair");
    });
  });
}

// P8-18 : thème sombre, après le thème clair (mêmes formats, mêmes contrôles bloquants).
for (const viewport of VIEWPORTS) {
  test.describe(`format ${viewport.name} px — thème sombre`, () => {
    useViewport(viewport);

    test(`galerie en thème sombre à ${viewport.name} px`, async ({ page }) => {
      test.skip(process.env.MF_UI_GALLERY !== "1", "Galerie sur demande uniquement (MF_UI_GALLERY=1).");
      test.setTimeout(DARK_PAGES.length * 30_000);
      await runGallery(page, viewport, DARK_PAGES, "sombre");
    });
  });
}
