import { expect, test } from "@playwright/test";
import { account, apiLogin, uiLogin } from "./fixtures";

test("historique IoT : consultation autorisée et fermeture", async ({ page, request }) => {
  // Espace où le parcours d’anomalie (exécuté juste avant, même API :8002) active l’IoT et crée les capteurs.
  const admin = account("TENANT_ADMIN", "fictif-transport");
  const headers = await apiLogin(request, admin);
  const response = await request.get("/api/v1/iot/sensors", { headers });
  expect(response.status()).toBe(200);
  const sensors = (await response.json()).items as { sensor_id: string; external_id: string }[];
  expect(sensors.length, "Préparer un capteur simulé dans la recette isolée avant ce test").toBeGreaterThan(0);
  await uiLogin(page, admin);
  await page.goto("/iot");
  const button = page.getByRole("button", { name: "Voir l’historique" }).first();
  await expect(button).toBeVisible();
  const historyResponse = page.waitForResponse((res) => /\/api\/v1\/iot\/sensors\/[^/]+\/history\?/.test(res.url()));
  await button.click();
  const history = await historyResponse;
  expect(history.status()).toBe(200);
  await expect(page.getByRole("region", { name: "Historique des mesures" })).toBeVisible();
  await page.getByRole("button", { name: "Fermer l’historique" }).click();
  await expect(page.getByRole("region", { name: "Historique des mesures" })).toHaveCount(0);
});
