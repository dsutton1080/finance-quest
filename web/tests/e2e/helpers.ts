import { test as base, expect } from '@testbed/playwright';
export { expect };
export const test = base.extend({
  page: async ({ page, request }, use) => {
    const people = await (await request.get(`${process.env.TB_API_URL}/people`)).json();
    if (people.people.length) await page.addInitScript((id: string) => localStorage.setItem('fq.me', id), String(people.people[0].id));
    await use(page);
  },
});
