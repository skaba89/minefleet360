import AxeBuilder from "@axe-core/playwright";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

import { account, apiLogin, openMissionAndWorkOrder, platformAccount, type Account } from "./fixtures";

/**
 * Écrans à la largeur d'un téléphone d'entrée de gamme (360 px) : aucune barre de défilement horizontale de la
 * page, aucun élément interactif hors de l'écran, cibles tactiles d'au moins 32 px de haut. Les tableaux larges
 * défilent dans leur propre conteneur. Chaque écran passe aussi axe (WCAG 2.2 A et AA), aucune règle désactivée.
 */
const VIEWPORTS = [
  { name: "téléphone 360 px", width: 360, height: 740, touch: true },
  { name: "tablette 768 px", width: 768, height: 1024, touch: true },
];

const ROUTES: Record<string, string[]> = {
  OPS_MANAGER: ["/", "/vehicules", "/flotte-gps", "/flotte-gps/zones", "/conducteurs", "/affectations", "/missions",
    "/atelier", "/atelier/fiabilite", "/maintenance", "/carburant", "/pieces", "/pneus", "/hse", "/hse/inspections",
    "/couts", "/pesees", "/indicateurs", "/copilote", "/mon-compte/securite"],
  HSE: ["/hse", "/hse/inspections", "/hse/checklists"],
  TENANT_ADMIN: ["/administration/sites", "/administration/utilisateurs", "/administration/journal",
    "/administration/lieux-matieres", "/administration/documents-exiges", "/juridique", "/pilotage-ia"],
  FINANCE: ["/couts"],
  // P13-12 : écrans jusque-là vus seulement par la galerie (1 rôle) ; groupes séparés, chacun dans son délai.
  "OPS_MANAGER:pilotage": ["/tour-de-controle", "/cockpits", "/rapports", "/qualite-donnees", "/objectifs-sites",
    "/mine", "/mes-saisies", "/iot", "/flotte-gps/alertes", "/vehicules/echeances", "/mon-compte/sessions"],
  DIRECTION: ["/", "/cockpits", "/rapports", "/indicateurs", "/couts"],
  // Rôle de terrain, périmètre d'un seul site : les écrans qu'il ouvre au téléphone.
  DISPATCHER: ["/", "/missions", "/affectations", "/mes-saisies", "/atelier", "/hse", "/cockpits"],
  "TENANT_ADMIN:annexes": ["/administration/sous-traitants", "/administration", "/mon-compte/sessions"],
  // Rôles de terrain du seed (site MINE-A) : écrans de leur menu réel (ROLE_PAGE_ACTION_MATRIX.md).
  DRIVER: ["/", "/mon-suivi", "/hse", "/hse/inspections", "/mes-saisies"],
  MECHANIC: ["/", "/tour-de-controle", "/vehicules", "/vehicules/echeances", "/flotte-gps", "/atelier", "/maintenance",
    "/iot", "/pneus", "/hse", "/hse/inspections", "/mes-saisies"],
  STOREKEEPER: ["/", "/tour-de-controle", "/vehicules", "/vehicules/echeances", "/flotte-gps", "/pneus", "/pieces"],
  FUEL_MANAGER: ["/", "/tour-de-controle", "/vehicules", "/vehicules/echeances", "/flotte-gps", "/conducteurs",
    "/affectations", "/carburant", "/hse", "/hse/inspections", "/cockpits", "/rapports", "/copilote", "/mes-saisies"],
  // P14-12 : pages publiques (aucune connexion), console plateforme, puis fiches mission et ordre de travail.
  PUBLIC: ["/connexion", "/mot-de-passe-oublie", "/activation", "/reinitialisation"],
  PLATFORM_ADMIN: ["/plateforme/societes", "/plateforme/plans", "/plateforme/abonnements", "/plateforme/facturation",
    "/plateforme/support", "/plateforme/nouvelle-societe", "/plateforme/etat"],
  "OPS_MANAGER:fiches": [],
};

/** Accès direct sans droit ni entrée de menu : refus propre attendu, jamais compté comme écran vérifié. */
const REFUSED: Record<string, string[]> = { DISPATCHER: ["/carburant"] };

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";

const OPEN_FORMS: Record<string, [string, string][]> = {
  OPS_MANAGER: [["/hse", "Déclarer un incident"], ["/hse/inspections", "Réaliser une inspection"], ["/atelier", "Signaler une panne"]],
  HSE: [["/hse/checklists", "Nouveau modèle ou nouvelle version"], ["/flotte-gps/zones", "Nouvelle zone"]],
  TENANT_ADMIN: [["/administration/sites", "Nouveau site"]],
  FINANCE: [],
};

const DETAILS: Record<string, [string, string][]> = {
  OPS_MANAGER: [["/vehicules", "/vehicules/"], ["/pneus", "/pneus/"],
    ["/hse", "/hse/"], ["/conducteurs", "/conducteurs/"]],
  HSE: [["/hse/inspections", "/hse/inspections/"]],
  "OPS_MANAGER:fiches": [["/missions", "/missions/"], ["/atelier", "/atelier/"]],
};

/** Données propres au groupe : créées par l'API, jamais héritées d'un autre parcours. */
const PREPARE: Record<string, (request: APIRequestContext, workspace: string) => Promise<void>> = {
  "OPS_MANAGER:fiches": openMissionAndWorkOrder,
};

async function login(page: Page, a: Omit<Account, "role">): Promise<void> {
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(a.workspace);
  await page.getByLabel("Adresse e-mail").fill(a.email);
  await page.getByLabel("Mot de passe").fill(a.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  await expect(page.getByRole("button", { name: "Se déconnecter" })).toBeVisible();
}

interface Problem {
  kind: string;
  detail: string;
}

async function audit(page: Page, touchTargets: boolean): Promise<Problem[]> {
  return page.evaluate((touchTargets) => {
    const problems: { kind: string; detail: string }[] = [];
    const width = document.documentElement.clientWidth;
    if (document.documentElement.scrollWidth > width + 1) {
      problems.push({ kind: "page", detail: `largeur ${document.documentElement.scrollWidth} > ${width}` });
    }
    const describe = (el: Element) =>
      `${el.tagName.toLowerCase()}${el.id ? "#" + el.id : ""}.${(el.getAttribute("class") ?? "").split(" ")[0]} « ${(el.textContent ?? "").trim().slice(0, 40)} »`;
    const scrollsInside = (el: Element) => {
      for (let p = el.parentElement; p; p = p.parentElement) {
        const style = getComputedStyle(p);
        if (["auto", "scroll"].includes(style.overflowX) && p.scrollWidth > p.clientWidth) return true;
      }
      return false;
    };
    // Les marqueurs de la carte flotte vivent dans un canvas panable/zoomable (MapLibre) : selon le
    // cadrage, un pin peut déborder du viewport sans être un défaut de mise en page.
    const inPannableMap = (el: Element) => el.closest(".fleet-map-canvas") !== null;
    for (const el of Array.from(document.querySelectorAll("button, a, input, select, textarea"))) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0 || getComputedStyle(el).visibility === "hidden") continue;
      if (r.right > width + 1 && !scrollsInside(el) && !inPannableMap(el)) problems.push({ kind: "hors-écran", detail: describe(el) });
      const type = el.getAttribute("type") ?? "";
      const control = ["BUTTON", "SELECT", "TEXTAREA"].includes(el.tagName) ||
        (el.tagName === "INPUT" && !["checkbox", "radio", "file", "hidden"].includes(type));
      const navLink = el.tagName === "A" && el.closest(".mainnav") !== null;
      if (touchTargets && (control || navLink) && r.height < 44) {
        problems.push({ kind: "cible<44px", detail: `${describe(el)} (${Math.round(r.height)} px)` });
      }
      if (touchTargets && ["INPUT", "SELECT", "TEXTAREA"].includes(el.tagName) && control && parseFloat(getComputedStyle(el).fontSize) < 16) {
        problems.push({ kind: "zoom-iOS", detail: `${describe(el)} (${getComputedStyle(el).fontSize})` });
      }
    }
    return problems;
  }, touchTargets);
}

/** Écarts d'accessibilité détectables automatiquement : ne remplace pas un essai au lecteur d'écran. */
async function accessibility(page: Page): Promise<Problem[]> {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  return violations.flatMap((v) => v.nodes.map((n) => ({
    kind: `axe ${v.id}`,
    detail: `${n.target.join(" ")} ${n.html.slice(0, 160)} ${(n.any[0] ?? n.all[0] ?? n.none[0])?.message ?? ""}`,
  })));
}

for (const viewport of VIEWPORTS) {
  test.describe(viewport.name, () => {
    test.use({ viewport: { width: viewport.width, height: viewport.height }, isMobile: true, hasTouch: viewport.touch });
    for (const [role, routes] of Object.entries(ROUTES)) {
  test(`écrans ${role}`, async ({ page, request }) => {
    // Clé « RÔLE:groupe » : même compte, autre lot d'écrans.
    test.setTimeout(240_000);
    // Cibles tactiles et zoom iOS vérifiés au format téléphone ; débordements à toutes les largeurs.
    const touchTargets = viewport.width <= 700;
    const checked: string[] = [];
    const anonymous = role === "PUBLIC";
    if (role === "PLATFORM_ADMIN") await login(page, { workspace: "mf-platform", ...platformAccount() });
    else if (!anonymous) {
      const a = account(role.split(":")[0]!);
      await apiLogin(request, a);
      await PREPARE[role]?.(request, a.workspace);
      await login(page, a);
    }
    const report: string[] = [];
    const check = async (name: string) => {
      // Certaines pages s'actualisent en continu : réseau « au repos » attendu au plus 5 s.
      await page.waitForLoadState("networkidle", { timeout: 5_000 }).catch(() => undefined);
      checked.push(name);
      for (const p of await audit(page, touchTargets)) report.push(`${name} [${p.kind}] ${p.detail}`);
      for (const p of await accessibility(page)) report.push(`${name} [${p.kind}] ${p.detail}`);
    };
    for (const route of routes) {
      await page.goto(route);
      // Écran réellement affiché : ni renvoi à la connexion, ni refus, ni page introuvable.
      await expect(page.locator("h1").first(), `${route} : titre absent`).toBeVisible();
      if (anonymous || role === "PLATFORM_ADMIN") await expect(page).toHaveURL(new RegExp(`${route}$`));
      await check(route);
    }
    for (const route of REFUSED[role] ?? []) {
      await page.goto(route);
      await expect(page.getByText("Vous n'avez pas accès à cette page."), `${route} : refus attendu`).toBeVisible();
      await check(`${route} (refus)`);
    }
    // Menu déplié, formulaires ouverts et fiches détaillées (premier élément de chaque liste).
    if (!anonymous) {
      await page.goto("/");
      await page.getByRole("button", { name: "Afficher le menu" }).click();
      await check("menu déplié");
    }
    for (const [route, button] of OPEN_FORMS[role] ?? []) {
      await page.goto(route);
      await page.getByRole("button", { name: button }).first().click();
      await check(`${route} + « ${button} »`);
    }
    for (const [route, linkPattern] of DETAILS[role] ?? []) {
      await page.goto(route);
      // Lien vers une fiche (identifiant), pas vers une sous-page comme /atelier/fiabilite.
      const fiche = new RegExp(`^${linkPattern}${UUID}$`);
      const hrefs = () => page.locator(`main a[href^="${linkPattern}"]`)
        .evaluateAll((links) => links.map((el) => el.getAttribute("href") ?? ""));
      await expect.poll(async () => (await hrefs()).some((h) => fiche.test(h)),
        { message: `aucune fiche à ouvrir depuis ${route}`, timeout: 10_000 }).toBe(true);
      await page.locator(`main a[href="${(await hrefs()).find((h) => fiche.test(h))!}"]`).first().click();
      await expect(page).toHaveURL(new RegExp(`${linkPattern}${UUID}$`));
      await check(`${route} → fiche`);
    }
    expect(report, report.join("\n")).toEqual([]);
    // Garde-fou : formulaires et fiches réellement ouverts (pas d'écran sauté silencieusement).
    const extra = (OPEN_FORMS[role]?.length ?? 0) + (DETAILS[role]?.length ?? 0) + (REFUSED[role]?.length ?? 0);
    expect(checked.length).toBe(routes.length + (anonymous ? 0 : 1) + extra);
  });
    }
  });
}
