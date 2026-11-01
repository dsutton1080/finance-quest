import { test, expect } from './helpers';
import { mkdir } from 'node:fs/promises';

test('create, delete and undo a rule', async ({ page, request, axe }, testInfo) => {
  const api = process.env.TB_API_URL!;
  const created: number[] = [];
  const name = `E2E ${testInfo.project.name} ${Date.now()}`;
  await mkdir('/tmp/fq-rules', { recursive: true });
  try {
    await page.goto('/transactions');
    const rows = page.locator('[data-transaction-id]:visible');
    await expect(rows.first()).toBeVisible();
    const all = (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions;
    let row = rows.first();
    for (let i = testInfo.project.name === 'mobile' ? 1 : 0; i < await rows.count(); i++) {
      const candidate = rows.nth(i);
      const id = await candidate.getAttribute('data-transaction-id');
      const txn = all.find((t: any) => t.transaction_id === id);
      if (txn && !txn.pending && txn.amount > 0) { row = candidate; break; }
    }
    const id = await row.getAttribute('data-transaction-id');
    const txn = all.find((t: any) => t.transaction_id === id);
    if (await row.evaluate(el => el.tagName === 'BUTTON')) await row.click();
    else await row.locator('td').nth(1).getByRole('button').click();
    await page.getByRole('button', { name: 'Make a rule', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog.getByText(/Applies to [1-9]\d* past transaction/)).toBeVisible();
    const category = page.locator('dialog label').filter({hasText: /^Category/}).locator('select');
    await expect(category.locator('option').nth(1)).toHaveCount(1);
    const choices = await category.locator('option').evaluateAll((els: HTMLOptionElement[]) => els.map(e => e.value));
    await category.selectOption(choices.find(v => v && v !== txn.effective_category)!);
    await dialog.getByLabel('Name (optional)').fill(name);
    await axe.check(page);
    await page.screenshot({ path: `/tmp/fq-rules/editor-${testInfo.project.name}.png`, fullPage: true });
    await dialog.getByRole('button', { name: 'Save rule' }).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions.find((t: any) => t.transaction_id === id)?.category_rule_id).toBeTruthy();
    const updated = (await (await request.get(`${api}/transactions?limit=100`)).json()).transactions.find((t: any) => t.transaction_id === id);
    created.push(updated.category_rule_id);
    if (await row.evaluate(el => el.tagName === 'BUTTON')) await row.click();
    else await row.locator('td').nth(1).getByRole('button').click();
    await expect(page.getByRole('button', { name: /Set by rule:/ }).first()).toBeVisible();
    await page.goto('/settings?section=rules');
    const rule = page.getByRole('button').filter({ hasText: 'Matches' }).filter({ hasText: name }).first();
    await expect(rule).toBeVisible();
    await axe.check(page);
    await page.screenshot({ path: `/tmp/fq-rules/settings-${testInfo.project.name}.png`, fullPage: true });
    await rule.click();
    page.once('dialog', d => void d.accept());
    const deletion = page.waitForResponse(r => r.url().endsWith(`/rules/${created[0]}`) && r.request().method() === 'DELETE');
    await page.getByRole('button', { name: 'Delete rule' }).click();
    const batchId = (await (await deletion).json()).batch_id;
    await page.goto('/settings?section=changes');
    const batch = page.locator(`[data-testid="change-batch"][data-batch-id="${batchId}"]`);
    await batch.getByRole('button', { name: 'Undo' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Undo', exact: true }).click();
    await expect.poll(async () => (await (await request.get(`${api}/rules`)).json()).rules.some((r: any) => r.id === created[0])).toBe(true);
  } finally {
    const remaining = (await (await request.get(`${api}/rules`)).json()).rules;
    for (const r of remaining.filter((r: any) => created.includes(r.id) || r.name === name)) await request.delete(`${api}/rules/${r.id}`).catch(() => {});
  }
});
