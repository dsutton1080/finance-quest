import { test, expect } from './helpers';

test('net worth is the first dashboard card', async ({ page }) => {
  await page.goto('/');
  const first = page.locator('.dash-grid > *').first();
  await expect(first).toHaveAttribute('data-card', 'hero');
  await expect(first.locator('[data-value="net-worth"]')).toBeVisible();
});
