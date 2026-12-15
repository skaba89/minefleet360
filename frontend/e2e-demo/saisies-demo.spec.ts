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

/** TOTP RFC 6238 (SHA1, 6 chiffres, 30 s), comme e2e/fixtures.ts : l'application d'authentification du testeur. */
function totp(base32Secret: string, offsetSeconds = 0): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const char of base32Secret.replace(/[\s=]/g, "").toUpperCase())
    bits += alphabet.indexOf(char).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g)!.map((b) => parseInt(b, 2)));
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(
    BigInt(Math.floor((Date.now() / 1000 + offsetSeconds) / 30)),
  );
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1]! & 0x0f;
  return ((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000)
    .toString()
    .padStart(6, "0");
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
  // Rôle à double authentification obligatoire : enrôlement à la première connexion, comme le présentateur
  // (la page d'activation n'a pas de menu : connexion à la main plutôt que par `login`).
  const page = await (await browser.newContext()).newPage();
  await page.goto("/connexion");
  await page.getByLabel("Code de l'espace de travail").fill(ops.tenant);
  await page.getByLabel("Adresse e-mail").fill(ops.email);
  await page.getByLabel("Mot de passe").fill(ops.password);
  await page.getByRole("button", { name: "Se connecter" }).click();
  const mfaRequired = page.getByText(
    "Votre rôle exige la double authentification",
  );
  await expect(mfaRequired.or(nav(page))).toBeVisible();
  if (await mfaRequired.isVisible()) {
    await page.getByLabel("Mot de passe actuel").fill(ops.password);
    await page.getByRole("button", { name: "Commencer" }).click();
    const secret = (await page.locator(".secret code").innerText()).replace(
      /\s/g,
      "",
    );
    await page.getByLabel(/code à 6 chiffres/).fill(totp(secret));
    await page.getByRole("button", { name: "Activer" }).click();
    await page.getByRole("button", { name: "J'ai conservé mes codes" }).click();
  }
  await expect(nav(page)).toBeVisible();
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
