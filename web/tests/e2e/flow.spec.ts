import { test, expect } from './helpers';

test('counts as changes, undo, and merchant rules', async ({ page, request, axe }, info) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const txns = (await (await request.get(`${api}/transactions?limit=50&person=${person}`)).json()).transactions;
  const rules = await (await request.get(`${api}/flow-rules`)).json();
  const candidates = txns.filter((t: any) => t.amount > 0 && !t.flow_override && !rules.some((r: any) => r.merchant_normalized === (t.merchant_name || t.name).toLowerCase().trim()));
  const txn = candidates[info.project.name === 'mobile' ? 10 : 0];
  expect(txn).toBeTruthy();
  const id = txn.transaction_id;
  const patch = (flow: string | null) => request.patch(`${api}/transactions/${id}/flow`, { data: { flow, apply_to_merchant: false } });
  let ruleKey = '';
  try {
    await page.goto('/transactions');
    const row = page.locator(`[data-transaction-id="${id}"]:visible`).first();
    await expect(row).toBeVisible();
    if (await row.evaluate(el => el.tagName === 'BUTTON')) await row.click(); else await row.locator('td').nth(1).getByRole('button').click();
    const dialog = page.getByRole('dialog');
    const select = dialog.getByLabel('Counts as', { exact: true });
    await expect(select.locator('option[value="income"]')).toHaveCount(0);
    await axe.check(page);
    const choice = txn.flow === 'external_transfer_out' ? 'spending' : 'external_transfer_out';
    await select.selectOption(choice);
    await dialog.getByRole('button', { name: 'Save counts as' }).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions.find((t: any) => t.transaction_id === id)?.flow_override).toBe(choice);
    const batch = (await (await request.get(`${api}/changes?limit=1`)).json()).batches[0];
    await page.goto('/settings?section=changes');
    const change = page.locator(`[data-testid="change-batch"][data-batch-id="${batch.batch_id}"]`);
    await expect(change).toContainText(/counts as/i);
    await change.getByRole('button', { name: 'Undo' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Undo', exact: true }).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions.find((t: any) => t.transaction_id === id)?.flow_override).toBeNull();
    await page.goto('/transactions');
    const row2 = page.locator(`[data-transaction-id="${id}"]:visible`).first();
    if (await row2.evaluate(el => el.tagName === 'BUTTON')) await row2.click(); else await row2.locator('td').nth(1).getByRole('button').click();
    await page.getByRole('dialog').getByLabel('Counts as', { exact: true }).selectOption(choice);
    await page.getByRole('dialog').getByRole('checkbox', { name: /Apply to all/ }).check();
    await page.getByRole('dialog').getByRole('button', { name: 'Save counts as' }).click();
    await expect.poll(async () => (await (await request.get(`${api}/flow-rules`)).json()).length).toBeGreaterThan(rules.length);
    const updated = await (await request.get(`${api}/flow-rules`)).json();
    ruleKey = updated.find((r: any) => !rules.some((old: any) => old.merchant_normalized === r.merchant_normalized)).merchant_normalized;
    await page.goto('/settings?section=flows');
    await expect(page.getByLabel(`Counts as for ${ruleKey}`)).toBeVisible();
    await page.getByLabel(`Counts as for ${ruleKey}`).locator('..').getByRole('button', { name: 'Delete' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Delete rule' }).click();
    await expect.poll(async () => (await (await request.get(`${api}/flow-rules`)).json()).some((r: any) => r.merchant_normalized === ruleKey)).toBe(false);
  } finally {
    await patch(null).catch(() => {});
    if (ruleKey) await request.delete(`${api}/flow-rules/${encodeURIComponent(ruleKey)}`).catch(() => {});
  }
});
