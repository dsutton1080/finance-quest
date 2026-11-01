import { test, expect } from './helpers';

test('dashboard cards have the expected visual order', async ({ page }, info) => {
  await page.setViewportSize(info.project.name === 'mobile' ? {width: 390, height: 844} : {width: 1280, height: 900});
  await page.goto('/');
  const hero = page.locator('[data-card="hero"]');
  await expect(hero.locator('[data-value="net-worth"]')).toBeVisible();
  await expect(page.getByRole('region', {name:'Data health'})).toBeVisible();
  const cards = page.locator('.dash-grid [data-card]');
  const boxes = await cards.evaluateAll(nodes => nodes.map(node => ({name: node.getAttribute('data-card'), ...(() => { const r = node.getBoundingClientRect(); return {x:r.x, y:r.y, bottom:r.bottom}; })()})));
  const heroBox = boxes.find(b => b.name === 'hero')!;
  expect(boxes.every(b => b.y >= heroBox.y)).toBeTruthy();
  if (info.project.name === 'mobile') {
    const expected = ['hero','safe','month','upcoming','budgets','health','recent','accounts','goals'];
    expect([...boxes].sort((a,b) => a.y-b.y).map(b => b.name)).toEqual(expected.filter(name => boxes.some(b => b.name === name)));
  }
  await page.screenshot({path:`/tmp/fq-dash/dashboard-${info.project.name}.png`, fullPage:true});
});

test('desktop columns stack cards without gaps', async ({page}, info) => {
  test.skip(info.project.name === 'mobile');
  await page.goto('/');
  await expect(page.getByRole('region', {name:'Data health'})).toBeVisible();
  const columns = page.locator('.dash-grid > div');
  const left = await columns.nth(0).locator('[data-card]').evaluateAll(nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {name:n.getAttribute('data-card'), x:r.x,y:r.y,bottom:r.bottom}; }));
  const right = await columns.nth(1).locator('[data-card]').evaluateAll(nodes => nodes.map(n => { const r=n.getBoundingClientRect(); return {name:n.getAttribute('data-card'), x:r.x,y:r.y,bottom:r.bottom}; }));
  expect(left[0].name).toBe('hero');
  expect(right[0].name).toBe('safe');
  expect(right[0].x).toBeGreaterThan(left[0].x);
  expect(right[0].y).toBe(left[0].y);
  for (const column of [left,right]) for (let i=1; i<column.length; i++) expect(column[i].y-column[i-1].bottom).toBeLessThanOrEqual(16);
});

test('business view keeps net worth above the reports link', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Business', exact: true }).click();
  const link = page.getByRole('link', { name: /Business reports/ });
  await expect(link).toBeVisible();
  const hero = page.locator('[data-card="hero"]');
  await expect(hero).toBeVisible();
  expect((await link.boundingBox())!.y).toBeGreaterThan((await hero.boundingBox())!.y);
});
