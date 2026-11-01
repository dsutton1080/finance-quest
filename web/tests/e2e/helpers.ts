import { test as base, expect } from '@testbed/playwright';
export { expect };

export async function cleanupMonth(request: any, person: number, minimumItems = 1) {
  const api = process.env.TB_API_URL!;
  const transactions = (await (await request.get(`${api}/transactions?limit=500&person=${person}`)).json()).transactions;
  const months = [...new Set(transactions.map((transaction: any) => transaction.date.slice(0, 7)))];
  for (const month of months) {
    const items = (await (await request.get(`${api}/cleanup-queue?month=${month}&person=${person}&limit=200`)).json()).items;
    if (items.length >= minimumItems) return { month, items };
  }
  throw new Error(`No seeded month has ${minimumItems} cleanup items`);
}

export async function latestDataMonth(request: any, person: number) {
  const api = process.env.TB_API_URL!;
  const transactions = (await (await request.get(`${api}/transactions?limit=1&person=${person}`)).json()).transactions;
  if (!transactions.length) throw new Error('No seeded transactions');
  return transactions[0].date.slice(0, 7);
}

export const monthName = (month: string) =>
  new Date(`${month}-01T12:00:00Z`).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export const test = base.extend({
  page: async ({ page, request }, use) => {
    const people = await (await request.get(`${process.env.TB_API_URL}/people`)).json();
    if (people.people.length) await page.addInitScript((id: string) => localStorage.setItem('fq.me', id), String(people.people[0].id));
    await use(page);
  },
});
