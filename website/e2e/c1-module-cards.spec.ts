import { expect, test } from '@playwright/test';

for (const language of ['fr', 'en']) {
  test(`available module cards — ${language}`, async ({ page }) => {
    await page.goto(language === 'fr' ? '/' : '/en/');
    const cards = page.locator('.available-cards article');
    await expect(cards).toHaveCount(7);
    await expect(cards.first().locator('.module-limit')).not.toBeEmpty();
    const link = cards.first().getByRole('link');
    await expect(link).toBeVisible();
    await link.click();
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(
      language === 'fr' ? 'Gestion de flotte' : 'Fleet Management',
    );
  });
}
