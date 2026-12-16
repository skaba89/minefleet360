import { createHmac } from "node:crypto";

import { expect, test, type Browser, type Page } from "@playwright/test";

import { demoAccounts, login, type DemoAccount } from "./demo";

// Saisies de la démonstration du 22 décembre (étapes 12, 13 et 19 de docs/qa/PRESENTATION_2026-12-22.md) :
// les scénarios S4 (mission bloquée qui repart), S5 (pesée en mode dégradé approuvée) et S8 (de la panne à la
// remise en service) sont joués à l'écran, sur les données chargées par `demo seed`. Ces gestes MODIFIENT la
// base : ce fichier tourne après les parcours en lecture seule (ordre alphabétique, `fullyParallel: false`) et
// ne rejoue jamais un scénario déjà consommé. Aucun numéro d'engin n'est figé : chaque test retrouve sa donnée.

const TENANT = "demo-bauxite";
const nav = (page: Page) =>
  page.getByRole("navigation", { name: "Navigation principale" });

function accounts(role: string): DemoAccount[] {
  return demoAccounts().filter((a) => a.tenant === TENANT && a.role === role);
}

async function open(browser: Browser, account: DemoAccount): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await login(page, account);
  return page;
}

/** TOTP RFC 6238 (SHA1, 6 chiffres, pas de 30 s), comme e2e/fixtures.ts : l'application d'authentification. */
function totpAt(base32Secret: string, step: number): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const char of base32Secret.replace(/[\s=]/g, "").toUpperCase())
    bits += alphabet.indexOf(char).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1]! & 0x0f;
  return ((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000)
    .toString()
    .padStart(6, "0");
}

// Un code ne sert qu'une fois : chaque connexion prend un pas jamais utilisé (courant ou suivant), sinon attend.
let lastStep = 0;
async function freshCode(secret: string): Promise<string> {
  for (;;) {
    const now = Math.floor(Date.now() / 30_000);
    const step = Math.max(now, lastStep + 1);
    if (step <= now + 1) {
      lastStep = step;
      return totpAt(secret, step);
    }
    await new Promise((resolve) => setTimeout(resolve, 2_000));
  }
}

// Secret TOTP du responsable des opérations, retenu après son enrôlement (S5) pour ses connexions suivantes.
let opsSecret: string | null = null;

/**
 * Connexion du responsable des opérations, rôle à double authentification obligatoire : enrôlement à la première
 * connexion (comme le présentateur), code de l'application ensuite. La page d'activation n'a pas de menu :
 * connexion à la main plutôt que par `login`.
 */
async function opsLogin(browser: Browser, ops: DemoAccount): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(ops.tenant);
  await page.getByLabel("Adresse e-mail").fill(ops.email);
  await page.getByLabel("Mot de passe").fill(ops.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  const enrolment = page.getByText(
    "Votre rôle exige la double authentification",
  );
  const challenge = page.getByLabel("Code de vérification");
  await expect(enrolment.or(challenge).or(nav(page))).toBeVisible();
  if (await enrolment.isVisible()) {
    await page.getByLabel("Mot de passe actuel").fill(ops.password);
    await page.getByRole("button", { name: "Commencer" }).click();
    opsSecret = (await page.locator(".secret code").innerText()).replace(
      /\s/g,
      "",
    );
    await page.getByLabel(/code à 6 chiffres/).fill(await freshCode(opsSecret));
    await page.getByRole("button", { name: "Activer" }).click();
    await page.getByRole("button", { name: "J'ai conservé mes codes" }).click();
  } else if (await challenge.isVisible()) {
    if (!opsSecret)
      throw new Error(
        "Double authentification déjà enrôlée hors de ce fichier : secret inconnu",
      );
    await challenge.fill(await freshCode(opsSecret));
    await page.getByRole("button", { name: "Valider le code" }).click();
  }
  await expect(nav(page)).toBeVisible();
  return page;
}

test("S4 : la mission suspendue (route bloquée) reprend à l'étape où elle s'était arrêtée", async ({
  browser,
}) => {
  // Le scénario est porté par un seul site : chercher le régulateur qui voit la mission suspendue.
  for (const dispatcher of accounts("DISPATCHER")) {
    const page = await open(browser, dispatcher);
    await nav(page)
      .getByRole("link", { name: "Missions", exact: true })
      .click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(
      "Missions",
    );
    const suspended = page.getByRole("row").filter({ hasText: "Suspendue" });
    await expect(page.getByRole("row").nth(1)).toBeVisible();
    if ((await suspended.count()) === 0) {
      await page.context().close();
      continue;
    }
    await suspended.first().getByRole("link").first().click();
    const heading = page.getByRole("heading", { level: 1 });
    await expect(heading).toContainText("Suspendue");
    await expect(page.locator("main")).toContainText("Piste coupée");
    await page.getByRole("button", { name: "Reprise", exact: true }).click();
    await expect(heading).not.toContainText("Suspendue");
    await expect(heading).toContainText("En route à vide");
    await expect(page.locator("main")).toContainText("Reprise —"); // l'historique garde la suspension et la reprise
    await expect(page.locator("main")).toContainText("Suspension —");
    await page.context().close();
    return;
  }
  throw new Error(
    "Aucune mission suspendue visible par un régulateur de demo-bauxite",
  );
});

test("S5 : le responsable des opérations approuve la pesée saisie en mode dégradé", async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const ops = accounts("OPS_MANAGER").find((a) => a.site === null)!;
  const page = await opsLogin(browser, ops);
  await nav(page).getByRole("link", { name: "Pesées", exact: true }).click();
  const pending = page
    .getByRole("row")
    .filter({ has: page.getByRole("button", { name: "Approuver" }) });
  await expect(pending.first()).toBeVisible();
  const ticket = (await pending.first().getByRole("cell").first().innerText())
    .trim()
    .split("\n")[0]!;
  await expect(pending.first()).toContainText("À approuver");
  await pending.first().getByRole("button", { name: "Approuver" }).click();
  const row = page.getByRole("row").filter({ hasText: ticket });
  await expect(row).not.toContainText("À approuver");
  await expect(row.getByRole("button", { name: "Approuver" })).toHaveCount(0);
  await page.context().close();
});

test("S8 : de la panne à la remise en service, sans auto-validation", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const chiefAccount = accounts("WORKSHOP_CHIEF").find((a) => a.site === null)!;
  let chief = await open(browser, chiefAccount);
  await nav(chief).getByRole("link", { name: "Atelier", exact: true }).click();
  const requested = chief
    .getByRole("row")
    .filter({ hasText: "Demandé" })
    .filter({ hasText: "Immobilisé" });
  await expect(requested.first()).toBeVisible();
  const site = (await requested.first().innerText()).match(
    /\b([A-Z]+-[A-Z]+) —/,
  )![1]!;
  await requested.first().getByRole("link").first().click();
  let heading = chief.getByRole("heading", { level: 1 });
  await expect(heading).toContainText("Demandé");
  const reference = (await heading.innerText()).match(/OT-\d+/)![0];
  // Rouvrir l'OT par le menu, comme à l'écran (pas de rechargement d'adresse).
  const openOrder = async (page: Page) => {
    await nav(page).getByRole("link", { name: "Atelier", exact: true }).click();
    await page
      .getByRole("row")
      .filter({ hasText: reference })
      .getByRole("link", { name: reference })
      .click();
  };

  // Le mécanicien du site de l'OT : son nom s'affiche dans son en-tête.
  const mechanicAccount = accounts("MECHANIC").find((a) => a.site === site)!;
  const mechanic = await open(browser, mechanicAccount);
  const mechanicName = (await mechanic.locator(".user-name").innerText())
    .split("\n")[0]!
    .trim();

  await chief.getByRole("button", { name: "Approuver" }).click();
  await chief
    .getByRole("form", { name: "Approuver la demande" })
    .getByRole("button", { name: "Approuver" })
    .click();
  await expect(heading).toContainText("Approuvé");
  await chief.getByRole("button", { name: "Assigner un mécanicien" }).click();
  const assign = chief.getByRole("form", { name: "Assigner un mécanicien" });
  await assign
    .getByRole("combobox", { name: "Mécanicien" })
    .selectOption({ label: mechanicName });
  await assign.getByRole("button", { name: "Assigner" }).click();
  await expect(heading).toContainText("Assigné");

  await openOrder(mechanic);
  const mechanicHeading = mechanic.getByRole("heading", { level: 1 });
  await expect(mechanicHeading).toContainText("Assigné");
  await mechanic
    .getByRole("button", { name: "Démarrer l'intervention" })
    .click();
  await expect(mechanicHeading).toContainText("En cours");
  await mechanic.getByRole("button", { name: "Saisir du temps" }).click();
  const labour = mechanic.getByRole("form", { name: "Saisir du temps" });
  await labour.getByLabel("Durée (minutes)").fill("90");
  await labour.getByRole("button", { name: "Enregistrer" }).click();
  await expect(mechanic.locator("main")).toContainText("1 h 30");
  const reportForm = mechanic.getByRole("form", {
    name: "Compte rendu d'intervention",
  });
  await reportForm
    .getByLabel("Diagnostic")
    .fill("Fuite d'huile au joint de culasse (démonstration)");
  await reportForm
    .getByLabel("Travaux réalisés")
    .fill("Joint remplacé, niveau d'huile refait (démonstration)");
  await reportForm
    .getByRole("button", { name: "Travaux terminés : passer au contrôle" })
    .click();
  await expect(mechanicHeading).toContainText("Contrôle qualité");
  // Le mécanicien ne valide pas son propre travail.
  await expect(
    mechanic.getByRole("button", {
      name: "Contrôle conforme : remettre en service",
    }),
  ).toHaveCount(0);

  // Le présentateur « actualise la page » : ici, nouvelle session du chef d'atelier (état relu au serveur).
  await chief.context().close();
  chief = await open(browser, chiefAccount);
  heading = chief.getByRole("heading", { level: 1 });
  await openOrder(chief);
  await expect(heading).toContainText("Contrôle qualité");
  await chief
    .getByRole("button", { name: "Contrôle conforme : remettre en service" })
    .click();
  await expect(heading).toContainText("Clôturé");
  await expect(chief.locator(".timeline")).toContainText("Remise en service");
  await chief.context().close();
  await mechanic.context().close();
});

test("S2 : le conducteur au permis expiré est refusé, motif affiché, rien n'est enregistré", async ({
  browser,
}) => {
  // Le jeu DEMO crée ce conducteur sur le premier site (BOKE-MINE), juste après les conducteurs des camions :
  // avant-dernier matricule du site (le dernier est le permis proche de l'échéance).
  const page = await open(
    browser,
    accounts("DISPATCHER").find((a) => a.site === "BOKE-MINE")!,
  );
  await nav(page)
    .getByRole("link", { name: "Affectations", exact: true })
    .click();
  await page.getByRole("button", { name: "Nouvelle affectation" }).click();
  const form = page.getByRole("form", { name: "Nouvelle affectation" });
  const vehicle = form.getByLabel("Véhicule disponible");
  await expect(
    vehicle.locator("option", { hasText: "DEMO-CAM-" }).first(),
  ).toBeAttached();
  // Un camion (permis C exigé) : sur un engin léger ou une pelle, le motif serait la catégorie ou l'habilitation.
  const truck = (
    await vehicle
      .locator("option", { hasText: "DEMO-CAM-" })
      .first()
      .innerText()
  ).trim();
  await vehicle.selectOption({ label: truck });
  const driver = form.getByLabel("Conducteur actif du même site");
  await expect(
    driver.locator("option", { hasText: "DEMO-MAT-" }).first(),
  ).toBeAttached();
  const options = (
    await driver.locator("option", { hasText: "DEMO-MAT-" }).allInnerTexts()
  ).map((o) => o.trim());
  const byNumber = [...options].sort(
    (x, y) =>
      Number(x.match(/DEMO-MAT-(\d+)/)![1]) -
      Number(y.match(/DEMO-MAT-(\d+)/)![1]),
  );
  await driver.selectOption({ label: byNumber[byNumber.length - 2]! });
  await form.getByRole("button", { name: "Affecter" }).click();
  const alert = form.getByRole("alert");
  await expect(alert).toContainText(
    "L'affectation ne respecte pas les conditions d'éligibilité.",
  );
  await expect(alert).toContainText("Permis expiré ou non valide");
  await expect(form.getByRole("status")).toHaveCount(0);
  await page.context().close();
});

test("S7 : demande de carburant, le demandeur ne peut pas l'approuver, le responsable des opérations l'approuve", async ({
  browser,
}) => {
  test.setTimeout(90_000);
  const fuelAccount = accounts("FUEL_MANAGER").find(
    (a) => a.site === "BOKE-MINE",
  )!;
  const fuel = await open(browser, fuelAccount);
  await nav(fuel).getByRole("link", { name: "Carburant", exact: true }).click();
  await fuel
    .getByRole("button", { name: "Demander un ravitaillement" })
    .click();
  const form = fuel.getByRole("form", { name: "Demande de ravitaillement" });
  const tank = (
    await form.getByLabel("Cuve").locator("option:checked").innerText()
  ).trim();
  const available = (text: string) =>
    Number(
      text.match(/([\d\s\u202f\u00a0]+) L disponible/)![1]!.replace(/\D/g, ""),
    );
  const before = available(tank);
  const assignment = form.getByLabel("Véhicule et conducteur");
  await expect(
    assignment.locator("option", { hasText: "DEMO-CAM-" }).first(),
  ).toBeAttached();
  const choice = (
    await assignment
      .locator("option", { hasText: "DEMO-CAM-" })
      .first()
      .innerText()
  ).trim();
  const fleet = choice.split(" — ")[0]!;
  await assignment.selectOption({ label: choice });
  // Relevé horaire au-delà du dernier relevé de ce camion (liste des demandes, colonne « Compteur »).
  const issues = fuel.getByRole("table").filter({ hasText: "Compteur" }).last();
  const lastHours = Math.max(
    0,
    ...(
      await issues.getByRole("row").filter({ hasText: fleet }).allInnerTexts()
    ).map((r) => Number(r.match(/(\d+(?:\.\d+)?) h/)?.[1] ?? 0)),
  );
  await form.getByLabel("Quantité demandée (L)").fill("150");
  await form.getByLabel("Compteur").selectOption({ label: "Horaire (h)" });
  await form.getByLabel(/^Valeur/).fill(String(lastHours + 6));
  await form.getByRole("button", { name: "Enregistrer la demande" }).click();
  const requested = issues
    .getByRole("row")
    .filter({ hasText: fleet })
    .filter({ hasText: "À approuver" });
  await expect(requested).toHaveCount(1);
  await expect(
    requested.getByRole("button", { name: "Approuver" }),
  ).toHaveCount(0); // quatre yeux
  await fuel.context().close();

  const ops = await opsLogin(
    browser,
    accounts("OPS_MANAGER").find((a) => a.site === null)!,
  );
  await nav(ops).getByRole("link", { name: "Carburant", exact: true }).click();
  const pending = ops
    .getByRole("row")
    .filter({ hasText: fleet })
    .filter({ hasText: "À approuver" });
  await pending.getByRole("button", { name: "Approuver" }).click();
  await expect(pending).toHaveCount(0);
  await ops.context().close();
  // Stock relu par le même gestionnaire (même site, même cuve) : le responsable des opérations voit les cuves
  // de tous les sites, la première de sa liste n'est pas forcément celle de la demande.
  const fuelAgain = await open(browser, fuelAccount);
  await nav(fuelAgain)
    .getByRole("link", { name: "Carburant", exact: true })
    .click();
  await fuelAgain
    .getByRole("button", { name: "Demander un ravitaillement" })
    .click();
  const tankAfter = (
    await fuelAgain
      .getByRole("form", { name: "Demande de ravitaillement" })
      .getByLabel("Cuve")
      .locator("option:checked")
      .innerText()
  ).trim();
  expect(tankAfter.split(" · ")[0]).toBe(tank.split(" · ")[0]);
  expect(before - available(tankAfter)).toBe(150);
  await fuelAgain.context().close();
});

test("S9 : incident HSE, action corrective, clôture refusée tant que l'action n'est pas vérifiée", async ({
  browser,
}) => {
  test.setTimeout(150_000);
  const title = `Chute de pierre sur la piste (démonstration ${Date.now()})`;
  const dispatcher = await open(
    browser,
    accounts("DISPATCHER").find((a) => a.site === "BOKE-MINE")!,
  );
  await nav(dispatcher)
    .getByRole("link", { name: "Sécurité (HSE)", exact: true })
    .click();
  await dispatcher
    .getByRole("button", { name: "Déclarer un incident" })
    .click();
  const declare = dispatcher.getByRole("form", {
    name: "Déclarer un incident",
  });
  await declare.getByLabel("Titre").fill(title);
  await declare
    .getByLabel("Description des faits")
    .fill("Bloc tombé sur la piste de roulage, aucun blessé (démonstration).");
  await declare
    .getByRole("button", { name: "Enregistrer la déclaration" })
    .click();
  await expect(dispatcher.getByRole("heading", { level: 1 })).toContainText(
    title,
  );
  const reference = (
    await dispatcher.getByRole("heading", { level: 1 }).innerText()
  ).match(/[A-Z]+-\d+(?:-\d+)?/)![0];
  await dispatcher.context().close();

  // Le responsable des opérations (responsable de l'action) : nom lu dans son en-tête.
  const opsAccount = accounts("OPS_MANAGER").find((a) => a.site === null)!;
  let ops = await opsLogin(browser, opsAccount);
  const opsName = (await ops.locator(".user-name").innerText())
    .split("\n")[0]!
    .trim();
  await ops.context().close();

  const hseAccount = accounts("HSE").find((a) => a.site === null)!;
  const openIncident = async (page: Page) => {
    await nav(page)
      .getByRole("link", { name: "Sécurité (HSE)", exact: true })
      .click();
    await page
      .getByRole("link", { name: new RegExp(reference) })
      .first()
      .click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(title);
  };
  let hse = await open(browser, hseAccount);
  await openIncident(hse);
  await hse.getByRole("button", { name: "Ouvrir l'enquête" }).click();
  await expect(hse.getByRole("button", { name: "Clôturer" })).toBeVisible();
  const action = "Purger le talus et baliser la zone (démonstration)";
  await hse
    .getByRole("button", { name: "Ajouter une action corrective" })
    .click();
  const actionForm = hse.getByRole("form", {
    name: "Ajouter une action corrective",
  });
  await actionForm.getByLabel("Action").fill(action);
  await actionForm.getByLabel("Responsable").selectOption({ label: opsName });
  await actionForm
    .getByLabel("Échéance")
    .fill(new Date(Date.now() + 86_400_000).toISOString().slice(0, 10));
  await actionForm
    .getByRole("button", { name: "Ajouter", exact: true })
    .click();
  await expect(
    hse.getByRole("row", { name: new RegExp(action.slice(0, 20)) }),
  ).toContainText("À réaliser");
  // Clôture tentée trop tôt : refus HSE_ACTIONS_PENDING.
  const close = async () => {
    await hse.getByRole("button", { name: "Clôturer" }).click();
    const form = hse.getByRole("form", { name: "Clôturer l'incident" });
    await form
      .getByLabel("Cause racine")
      .fill("Talus non purgé après les pluies (démonstration).");
    await form.getByRole("button", { name: "Clôturer" }).click();
    return form;
  };
  const early = await close();
  await expect(early.getByRole("alert")).toContainText(
    "Des actions correctives restent à réaliser ou à vérifier",
  );
  await hse.context().close();

  ops = await opsLogin(browser, opsAccount);
  await openIncident(ops);
  const opsRow = ops.getByRole("row", {
    name: new RegExp(action.slice(0, 20)),
  });
  await opsRow.getByRole("button", { name: "Déclarer réalisée" }).click();
  const done = ops.getByRole("form", { name: `Déclarer réalisée : ${action}` });
  await done
    .getByLabel("Ce qui a été fait")
    .fill("Talus purgé, zone balisée et contrôlée (démonstration).");
  await done.getByRole("button", { name: "Déclarer réalisée" }).click();
  await expect(opsRow).toContainText("Réalisée, à vérifier");
  await ops.context().close();

  hse = await open(browser, hseAccount);
  await openIncident(hse);
  const hseRow = hse.getByRole("row", {
    name: new RegExp(action.slice(0, 20)),
  });
  await hseRow.getByRole("button", { name: "Vérifier" }).click();
  await expect(hseRow).toContainText("Vérifiée");
  await close();
  await expect(hse.getByRole("heading", { level: 1 })).toContainText("Clôturé");
  await hse.context().close();
});
