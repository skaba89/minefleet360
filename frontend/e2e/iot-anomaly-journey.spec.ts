/**
 * P01-D : une mesure anormale reçue par la route machine est traitée jusqu'à sa clôture, par deux personnes.
 *
 * Équipement FICTIF déclaré « physique » dans une base éphémère : seule une mesure de cette provenance produit
 * une anomalie à examiner. Ce parcours vérifie le logiciel ; il ne qualifie aucun matériel.
 *
 * Prérequis (job e2e-isolation) : API avec MF_IOT_TELEMETRY_ENABLED=true, seuils fictifs 600–1000 kPa et
 * provisionnement IoT ouvert pour l'espace fictif-transport.
 */
import { randomUUID } from "node:crypto";

import { expect, test, type APIRequestContext, type Browser, type Page } from "@playwright/test";

import { account, apiLogin, uiLogin } from "./fixtures";

const WORKSPACE = "fictif-transport";
const API = "/api/v1";
type Headers = Record<string, string>;

async function created<T>(request: APIRequestContext, headers: Headers, path: string, data: object): Promise<T> {
  const response = await request.post(`${API}${path}`, { headers, data });
  expect(response.status(), `${path} : ${response.status() === 201 ? "" : await response.text()}`).toBe(201);
  return (await response.json()) as T;
}

async function signIn(browser: Browser, role: string): Promise<Page> {
  const page = await (await browser.newContext()).newPage();
  await uiLogin(page, account(role, WORKSPACE));
  return page;
}

async function openSensor(page: Page, sensor: string): Promise<void> {
  await page.goto("/iot");
  await page.getByRole("row", { name: new RegExp(sensor) }).getByRole("button", { name: "Voir l’historique" }).click();
  await expect(page.getByRole("heading", { name: `Capteur sélectionné : ${sensor}` })).toBeVisible();
}

const anomaly = (page: Page) =>
  page.getByRole("region", { name: "Historique des anomalies" }).getByRole("row", { name: /Pression basse/ });
const form = (page: Page, action: string) => page.getByRole("form", { name: new RegExp(`^${action} — Pression basse`) });

test("anomalie de roue : réception, affectation, prise en compte, clôture et refus", async ({ browser, request }) => {
  test.setTimeout(120_000);
  const suffix = randomUUID().slice(0, 8);
  const sensor = `E2E-FICTIF-${suffix}`;
  const admin = await apiLogin(request, account("TENANT_ADMIN", WORKSPACE));
  const workshop = await apiLogin(request, account("WORKSHOP_CHIEF", WORKSPACE));
  const chief = await (await request.get(`${API}/me`, { headers: workshop })).json();
  const site = chief.grants.find((g: { site_id: string | null }) => g.site_id)?.site_id
    ?? (await (await request.get(`${API}/sites`, { headers: admin })).json()).items[0].site_id;

  const { manufacturer_id } = await created<{ manufacturer_id: string }>(request, admin, "/iot/manufacturers", {
    name: `Constructeur fictif ${suffix}`,
  });
  const { gateway_id } = await created<{ gateway_id: string }>(request, admin, "/iot/gateways", {
    site_id: site, manufacturer_id, external_id: `GW-${sensor}`, model: "FICTIF", source_kind: "PHYSICAL",
  });
  await created(request, admin, "/iot/sensors", {
    gateway_id, manufacturer_id, external_id: sensor, model: "FICTIF", sensor_kind: "TPMS",
  });
  const { token, credential_id } = await created<{ token: string; credential_id: string }>(
    request, admin, `/iot/gateways/${gateway_id}/credentials`, { expires_in_days: 1 },
  );
  const send = (data: object) =>
    request.post(`${API}/iot/telemetry/tpms`, { headers: { Authorization: `Bearer ${token}` }, data });
  const low = {
    sensor_external_id: sensor, external_event_id: `evt-${suffix}`, measured_at: new Date().toISOString(),
    pressure: 400, unit: "kPa", temperature_c: 40,
  };

  // Mesure anormale, renvoi après réponse perdue, puis contenu divergent sous le même identifiant.
  const first = await send(low);
  expect(first.status(), await first.text()).toBe(200);
  expect((await first.json()).status).toBe("ACCEPTED");
  expect((await (await send(low)).json()).status).toBe("REPLAYED");
  expect((await send({ ...low, pressure: 800 })).status()).toBe(409);

  // L'exploitation retrouve UNE anomalie, malgré le renvoi, et l'affecte à l'atelier.
  const ops = await signIn(browser, "OPS_MANAGER");
  await openSensor(ops, sensor);
  await expect(anomaly(ops)).toHaveCount(1);
  await expect(anomaly(ops)).toContainText("En attente");
  await form(ops, "Qualifier").getByLabel("Motif de la décision").fill("Pression à contrôler (essai fictif)");
  await form(ops, "Qualifier").getByRole("button", { name: "Qualifier" }).click();
  await expect(anomaly(ops)).toContainText("Qualifiée");
  const assign = form(ops, "M'affecter");
  await assign.getByLabel("Affectataire").selectOption(chief.user_account_id);
  await assign.getByLabel("Motif de la décision").fill("Contrôle par l'atelier");
  await assign.getByRole("button", { name: "Affecter" }).click();
  await expect(anomaly(ops)).toContainText(`Affectée — ${chief.display_name}`);
  // Seul l'affectataire prend en compte, et rien ne se clôture avant.
  await expect(form(ops, "Prendre en compte")).toHaveCount(0);
  await expect(form(ops, "Clôturer")).toHaveCount(0);

  const garage = await signIn(browser, "WORKSHOP_CHIEF");
  await openSensor(garage, sensor);
  await form(garage, "Prendre en compte").getByLabel("Motif de la décision").fill("Vu, contrôle en cours");
  await form(garage, "Prendre en compte").getByRole("button", { name: "Prendre en compte" }).click();
  await expect(anomaly(garage)).toContainText("Prise en compte");
  const close = form(garage, "Clôturer");
  await close.getByLabel("Motif de la décision").fill("Pression reprise au manomètre (fictif)");
  await expect(close.getByRole("button", { name: "Clôturer" }), "motif codé obligatoire").toBeDisabled();
  await close.getByLabel("Motif de clôture").selectOption({ label: "Pression corrigée" });
  await close.getByRole("button", { name: "Clôturer" }).click();
  await expect(anomaly(garage)).toContainText("Clôturée — Pression corrigée");
  await expect(form(garage, "Réaffecter|Me réaffecter|Clôturer|Prendre en compte")).toHaveCount(0);

  // L'état clos est persisté et vu par l'autre personne après rechargement complet.
  await openSensor(ops, sensor);
  await expect(anomaly(ops)).toContainText("Clôturée — Pression corrigée");

  // La direction consulte sans pouvoir décider.
  const direction = await signIn(browser, "DIRECTION");
  await openSensor(direction, sensor);
  await expect(anomaly(direction)).toContainText("Clôturée");
  await expect(direction.getByRole("form", { name: /Pression basse/ })).toHaveCount(0);

  // Une autre société ne voit ni l'équipement ni son historique.
  const stranger = await apiLogin(request, account("TENANT_ADMIN", "fictif-minier"));
  const foreign = await (await request.get(`${API}/iot/gateways?page_size=100`, { headers: stranger })).json();
  expect(foreign.items.map((g: { gateway_id: string }) => g.gateway_id)).not.toContain(gateway_id);
  expect((await request.get(`${API}/iot/gateways/${gateway_id}/credentials`, { headers: stranger })).status()).toBe(404);

  // Identifiant révoqué : refus dès la requête suivante.
  const revoked = await request.post(`${API}/iot/gateways/${gateway_id}/credentials/${credential_id}/revoke`, { headers: admin });
  expect(revoked.status()).toBe(204);
  expect((await send({ ...low, external_event_id: `evt-${suffix}-2` })).status()).toBe(401);
});

test("identifiant de passerelle : émission, remplacement et révocation depuis l'écran", async ({ browser, request }) => {
  test.setTimeout(90_000);
  const suffix = randomUUID().slice(0, 8);
  const gateway = `GW-ECRAN-${suffix}`;
  const admin = await apiLogin(request, account("TENANT_ADMIN", WORKSPACE));
  const site = (await (await request.get(`${API}/sites`, { headers: admin })).json()).items[0].site_id;
  const { manufacturer_id } = await created<{ manufacturer_id: string }>(request, admin, "/iot/manufacturers", {
    name: `Constructeur fictif ${suffix}`,
  });
  const { gateway_id } = await created<{ gateway_id: string }>(request, admin, "/iot/gateways", {
    site_id: site, manufacturer_id, external_id: gateway, model: "FICTIF", source_kind: "PHYSICAL",
  });
  await created(request, admin, "/iot/sensors", {
    gateway_id, manufacturer_id, external_id: `C-${suffix}`, model: "FICTIF", sensor_kind: "TPMS",
  });
  const send = (token: string, event: string) => request.post(`${API}/iot/telemetry/tpms`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { sensor_external_id: `C-${suffix}`, external_event_id: `${event}-${suffix}`, measured_at: new Date().toISOString(), pressure: 800, unit: "kPa", temperature_c: 40 },
  });

  const page = await signIn(browser, "TENANT_ADMIN");
  const open = async () => {
    await page.goto("/iot");
    await page.getByRole("row", { name: new RegExp(gateway) }).getByRole("button", { name: "Identifiants" }).click();
  };
  const panel = page.getByRole("region", { name: `Identifiants machine : ${gateway}` });
  const secret = panel.getByRole("region", { name: "Nouveau jeton" });
  const issue = async (button: string): Promise<string> => {
    await panel.getByRole("button", { name: button }).click();
    const token = (await secret.locator("code").textContent())!;
    await panel.getByRole("button", { name: "J'ai enregistré le jeton" }).click();
    await expect(secret).toHaveCount(0);
    return token;
  };
  const short = (token: string) => token.split(".")[1]!.slice(0, 8);
  const revoke = async (token: string) => {
    await panel.getByRole("button", { name: `Révoquer ${short(token)}` }).click();
    await panel.getByRole("button", { name: "Révoquer définitivement" }).click();
    await expect(panel.getByRole("row", { name: new RegExp(short(token)) })).toContainText("Révoqué");
  };

  await open();
  const first = await issue("Émettre un identifiant");
  expect((await send(first, "a")).status()).toBe(200);
  // Remplacement sans coupure : les deux jetons fonctionnent jusqu'à la révocation du premier.
  const second = await issue("Émettre le remplaçant");
  await expect(panel.getByRole("note")).toContainText("Deux identifiants sont utilisables");
  expect((await send(first, "b")).status()).toBe(200);
  expect((await send(second, "c")).status()).toBe(200);
  await revoke(first);
  expect((await send(first, "d")).status()).toBe(401);
  expect((await send(second, "e")).status()).toBe(200);

  // Après rechargement, la liste subsiste et aucun secret n'est retrouvable.
  await open();
  await expect(panel.getByRole("row", { name: new RegExp(short(second)) })).toContainText("Utilisable");
  expect(await page.content()).not.toContain(second.split(".")[2]!);
  await revoke(second);
  expect((await send(second, "f")).status()).toBe(401);
});
