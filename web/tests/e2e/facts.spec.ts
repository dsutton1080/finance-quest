import { test, expect } from './helpers';

test('manage household facts accessibly', async ({page, request, axe}, info) => {
  const text = `Test household fact ${info.project.name} ${Date.now()}`;
  const api = process.env.TB_API_URL!;
  try {
    await page.goto('/settings?section=facts');
    await expect(page.getByRole('heading', {name:'Household facts'})).toBeVisible();
    await page.getByLabel('Fact', {exact:true}).fill(text);
    await page.getByRole('button', {name:'Add fact'}).click();
    await expect(page.getByText(text, {exact:true})).toBeVisible();
    await axe.check(page);
    await page.getByText(text, {exact:true}).locator('..').getByRole('button', {name:'Delete'}).click();
    await page.getByRole('dialog').getByRole('button', {name:'Delete fact'}).click();
    await expect(page.getByText(text, {exact:true})).toHaveCount(0);
  } finally {
    const response = await request.get(`${api}/facts`);
    if (response.ok()) for (const g of (await response.json()).groups) for (const f of g.facts) if (f.text === text) await request.delete(`${api}/facts/${f.fact_id}`);
  }
});
