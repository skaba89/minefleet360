import { expect, test } from "@playwright/test";

import { demo, login } from "./demo";

test("Enterprise theme follows explicit and system preferences", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ colorScheme: "dark" });
  await login(page, demo("AUDITOR"));
  const shell = page.locator(".shell");
  const theme = page.locator(".theme-picker").getByRole("combobox");
  await expect(theme).toBeVisible();
  await expect(theme).toHaveValue("light");
  await expect(shell).toHaveAttribute("data-enterprise-theme", "light");
  await theme.selectOption("dark");
  await expect(shell).toHaveAttribute("data-enterprise-theme", "dark");
  await theme.selectOption("system");
  await expect(shell).toHaveAttribute("data-enterprise-theme", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(shell).toHaveAttribute("data-enterprise-theme", "light");
  await theme.selectOption("dark");
  await expect(shell).toHaveAttribute("data-enterprise-theme", "dark");
  await expect(page.getByRole("navigation", { name: "Navigation principale" })).toBeVisible();
  await expect(page.getByText("Véhicules disponibles", { exact: true })).toBeVisible();
});
