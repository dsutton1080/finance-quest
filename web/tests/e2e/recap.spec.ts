import { test, expect } from './helpers';

const spendingFlows = 'spending,card_payment_unlinked';

test('monthly recap calendar opens a day of spending on mobile', async ({ page, request }, info) => {
  test.skip(info.project.name !== 'mobile', 'The recap interaction is specified at the mobile viewport.');
  await page.setViewportSize({ width: 390, height: 844 });
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const transactions = (await (await request.get(`${api}/transactions?limit=500&person=${person}&flows=${encodeURIComponent(spendingFlows)}`)).json()).transactions;
  const candidate = transactions.find((transaction: any) => transaction.amount > 0);
  expect(candidate).toBeTruthy();
  const month = candidate.date.slice(0, 7);
  const recap = await (await request.get(`${api}/recap?month=${month}&person=${person}`)).json();
  const day = recap.daily.find((row: any) => row.spent > 0 && row.count > 0);
  expect(day).toBeTruthy();
  const dayTransactions = (await (await request.get(`${api}/transactions?start=${day.date}&end=${day.date}&flows=${encodeURIComponent(spendingFlows)}&person=${person}&limit=500`)).json()).transactions;
  expect(dayTransactions).toHaveLength(day.count);
  expect(dayTransactions.reduce((total: number, transaction: any) => total + transaction.amount, 0)).toBeCloseTo(day.spent, 2);

  await page.goto('/recap');
  await page.getByLabel('Recap month').fill(month);
  const calendar = page.getByRole('group', { name: 'Daily spending calendar' });
  await expect(calendar).toBeVisible();
  const cell = calendar.locator(`[data-spending-date="${day.date}"]`);
  await expect(cell).toBeVisible();
  await cell.click();

  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  const formattedTotal = Math.abs(day.spent).toLocaleString('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2 });
  await expect(dialog).toContainText(formattedTotal);
  await expect(dialog.getByRole('list', { name: 'Day transactions' }).locator('li')).toHaveCount(day.count);
  const link = dialog.getByRole('link', { name: 'Open in Transactions' });
  const href = new URL(await link.getAttribute('href')!, 'http://finance-quest.test');
  expect(href.pathname).toBe('/transactions');
  expect(href.searchParams.get('start')).toBe(day.date);
  expect(href.searchParams.get('end')).toBe(day.date);
  expect(href.searchParams.get('flows')).toBe(spendingFlows);
  expect(href.searchParams.get('person')).toBe(String(person));
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBeTruthy();
});
