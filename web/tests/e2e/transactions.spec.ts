import { test, expect } from './helpers';

test('desktop transactions group rows and keep filters compact', async ({ page }, info) => {
  test.skip(info.project.name === 'mobile');
  await page.goto('/transactions');
  const table = page.getByRole('table');
  await expect(table).toBeVisible();
  await expect(table.getByRole('columnheader', { name: 'Date', exact: true })).toHaveCount(0);
  await expect(table.locator('tbody th[scope="rowgroup"]').first()).toBeVisible();
  // Exact text: the books badge, not categories such as "Personal Care".
  await expect(table.locator('tbody tr[data-transaction-id]').getByText('Personal', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Clear filters', exact: true })).toHaveCount(0);

  const account = page.getByLabel('Account');
  const value = await account.locator('option').evaluateAll(options => options[1]?.getAttribute('value'));
  expect(value).toBeTruthy();
  await account.selectOption(value!);
  await expect(page.getByRole('button', { name: 'Clear filters', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Clear filters', exact: true }).click();

  await page.getByRole('button', { name: 'Business', exact: true }).click();
  await expect(table.locator('tbody tr[data-transaction-id]').first()).toBeVisible();
  await expect(table.locator('tbody tr[data-transaction-id]').filter({ hasText: 'Business' }).first()).toBeVisible();
});

test('mobile transactions still expose filters', async ({ page }, info) => {
  test.skip(info.project.name !== 'mobile');
  await page.goto('/transactions');
  await expect(page.getByRole('button', { name: /^Filters/ })).toBeVisible();
});
