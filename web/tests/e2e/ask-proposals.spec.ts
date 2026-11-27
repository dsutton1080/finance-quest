import { test, expect } from './helpers';

test.describe.configure({ mode: 'serial' });

for (const flow of ['apply', 'dismiss', 'stale'] as const) {
  test(`proposal ${flow} survives history`, async ({ page, request, axe }, testInfo) => {
    const api = process.env.TB_API_URL!;
    const index = testInfo.project.name === 'mobile' ? 1 : 0;
    // Match the stub's order (Python: date, then transaction_id by code point, newest first).
    // localeCompare ignores case, so ties on date could pick a different transaction than the stub.
    const desc = (a: string, b: string) => (a < b ? 1 : a > b ? -1 : 0);
    const getTxns = async () => (await (await request.get(`${api}/transactions?limit=100&pending=false`)).json()).transactions.sort((a: any, b: any) => desc(a.date, b.date) || desc(a.transaction_id, b.transaction_id));
    const txns = await getTxns();
    const txn = txns[index];
    const patch = (category: string | null) => request.patch(`${api}/transactions/${txn.transaction_id}/category`, { data: { category, apply_to_merchant: false } });
    try {
      await page.goto('/ask');
      await page.getByLabel('Message').fill(`[stub:propose] ${index ? '[second]' : ''} fix this`);
      await page.getByRole('button', { name: 'Send' }).click();
      await expect(page.getByRole('button', { name: 'Apply', exact: true })).toBeVisible();
      await axe.check(page);
      if (flow === 'stale') {
        const categories = (await (await request.get(`${api}/categories`)).json()).categories;
        const choice = categories.find((c: any) => c.code !== txn.effective_category && c.code !== txn.category_override);
        expect((await patch(choice.code)).ok()).toBeTruthy();
      }
      await page.getByRole('button', { name: flow === 'dismiss' ? 'Dismiss' : 'Apply', exact: true }).click();
      const status = flow === 'dismiss' ? 'Dismissed' : flow === 'stale' ? 'Out of date — ask again' : 'Applied';
      await expect(page.getByText(status, { exact: true })).toBeVisible();
      if (flow === 'apply') {
        await expect.poll(async () => (await getTxns()).find((t: any) => t.transaction_id === txn.transaction_id).category_override).not.toEqual(txn.category_override);
      }
      await page.goto('/transactions');
      await page.goto('/ask');
      if (testInfo.project.name === 'mobile') await page.getByRole('button', { name: 'History' }).click();
      await page.getByRole('button', { name: /\[stub:propose\]/ }).first().click();
      await expect(page.getByText(status, { exact: true })).toBeVisible();
      if (flow === 'apply') {
        await page.getByRole('button', { name: 'Undo', exact: true }).click();
        await expect(page.getByText('Undone', { exact: true })).toBeVisible();
        await expect.poll(async () => (await getTxns()).find((t: any) => t.transaction_id === txn.transaction_id).category_override).toEqual(txn.category_override);
      }
    } finally { await patch(txn.category_override).catch(() => {}); }
  });
}
