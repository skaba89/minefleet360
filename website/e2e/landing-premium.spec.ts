import { expect, test } from '@playwright/test';

for (const lang of ['fr', 'en'] as const) {
  test(`landing ${lang}: accès à la démonstration et aux modules`, async ({ page }) => {
    await page.goto(lang === 'fr' ? '/' : '/en/');
    const hero = page.locator('main .hero');
    await expect(hero.getByRole('heading', { level: 1 })).toBeVisible();
    const demo = hero.getByRole('link', { name: lang === 'fr' ? 'Demander une démonstration' : 'Request a demo' });
    await expect(demo).toBeVisible();
    await expect(hero.getByRole('link', { name: lang === 'fr' ? 'Voir les modules' : 'See the modules' })).toBeVisible();
    await demo.click();
    await expect(page).toHaveURL(/\/contact\/$/);
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
  });
}
