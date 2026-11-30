import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

const paths = ['/', '/en/', '/solutions/', '/solutions/gestion-du-carburant/', '/solutions/vision-ai/', '/secteurs/', '/offres/', '/equipements/', '/securite/', '/contact/', '/confidentialite/', '/ressources/gps-et-tonnage/', '/questions-frequentes/'];

for (const path of paths) {
  test(`${path} : accessible et sans débordement`, async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
    await page.goto(path);
    const results = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa']).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target).join(' | ')}`)).toEqual([]);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    expect(errors).toEqual([]);
  });
}

test('le changement de langue conserve la page', async ({ page }) => {
  await page.goto('/solutions/gestion-des-pneus/');
  await page.getByRole('link', { name: 'English' }).click();
  await expect(page).toHaveURL(/\/en\/solutions\/tire-management\/$/);
  await expect(page.getByRole('heading', { level: 1 })).toHaveText('Tire Management');
});

test('un module non développé est annoncé comme tel', async ({ page }) => {
  await page.goto('/solutions/smart-dispatch/');
  await expect(page.getByText('Bientôt disponible')).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Fonctionnalités envisagées' })).toBeVisible();
});

test('page inconnue : 404 utile', async ({ page }) => {
  expect((await page.goto('/inconnue/'))?.status()).toBe(404);
  await expect(page.getByRole('heading', { name: 'Page introuvable' })).toBeVisible();
});
