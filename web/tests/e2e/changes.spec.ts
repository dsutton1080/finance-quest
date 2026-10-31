import { test, expect } from './helpers';

test.describe.configure({ mode: 'serial' });

test('recent changes is accessible', async ({ page, axe }) => {
  await page.goto('/settings?section=changes');
  await expect(page.getByRole('heading', { name: 'Recent changes' })).toBeVisible();
  await expect(page.getByText('Loading changes…')).toBeHidden();
  await axe.check(page);
});

test('conflicting change can be restored', async ({ page, request }, testInfo) => {
  const api = process.env.TB_API_URL!;
  const txns = await (await request.get(`${api}/transactions?limit=10`)).json();
  const txn = txns.transactions[testInfo.project.name === 'mobile' ? 1 : 0];
  const categories = (await (await request.get(`${api}/categories`)).json()).categories;
  const choices = categories.filter((c: {code: string}) => c.code !== txn.effective_category && c.code !== txn.category_override).slice(0, 2);
  const patch = (category: string | null) => request.patch(`${api}/transactions/${txn.transaction_id}/category`, { data: { category, apply_to_merchant: false } });
  try {
    expect((await patch(choices[0].code)).ok()).toBeTruthy();
    const older = (await (await request.get(`${api}/changes?limit=1`)).json()).batches[0].batch_id;
    expect((await patch(choices[1].code)).ok()).toBeTruthy();
    await page.goto('/settings?section=changes');
    const batch = page.locator(`[data-testid="change-batch"][data-batch-id="${older}"]`);
    await batch.getByRole('button', { name: 'Undo' }).click({ timeout: 5000 });
    await page.getByRole('dialog').getByRole('button', { name: 'Undo', exact: true }).click();
    await expect(page.getByText('Changed again since — undo the newer change first.')).toBeVisible();
    expect((await request.post(`${api}/changes/${older}/undo`)).status()).toBe(409);
  } finally { await patch(txn.category_override).catch(() => {}); }
});

test('recategorize in transaction detail and undo', async ({ page, request }) => {
  const api = process.env.TB_API_URL!;
  await page.goto('/transactions');
  const row = page.locator('[data-transaction-id]:visible').first();
  await expect(row).toBeVisible();
  const id = await row.getAttribute('data-transaction-id');
  expect(id).toBeTruthy();
  const all = await (await request.get(`${api}/transactions?limit=100`)).json();
  const txn = all.transactions.find((t: any) => t.transaction_id === id);
  expect(txn).toBeTruthy();
  const patch = (category: string | null) => request.patch(`${api}/transactions/${id}/category`, { data: { category, apply_to_merchant: false } });
  try {
    if (await row.evaluate(el => el.tagName === 'BUTTON')) await row.click(); else await row.locator('td').nth(1).getByRole('button').click();
    const dialog = page.getByRole('dialog');
    const select = dialog.getByLabel('Transaction category');
    const options = await select.locator('option').evaluateAll((els: HTMLOptionElement[]) => els.map(e => e.value));
    const choice = options.find((value: string) => value && value !== txn.effective_category)!;
    await select.selectOption(choice);
    await expect(dialog.getByLabel('Apply category to merchant')).not.toBeChecked();
    await dialog.getByRole('button', { name: 'Save category' }).click();
    await expect.poll(async () => (await (await request.get(`${api}/changes?limit=1`)).json()).batches[0]?.items?.[0]?.summary).toBeTruthy();
    const batch = (await (await request.get(`${api}/changes?limit=1`)).json()).batches[0];
    await page.goto('/settings?section=changes');
    const first = page.getByTestId('change-batch').filter({ hasText: batch.items[0].summary }).first();
    await expect(first).toContainText(batch.items[0].summary);
    await first.getByRole('button', { name: 'Undo' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Undo', exact: true }).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions.find((t: any) => t.transaction_id === id)?.category_override).toEqual(txn.category_override);
  } finally { await patch(txn.category_override).catch(() => {}); }
});
