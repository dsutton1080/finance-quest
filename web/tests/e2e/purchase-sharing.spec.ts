import { test, expect } from './helpers';

const api = () => process.env.TB_API_URL!;
const sharing = async (request: any, id: number) =>
  (await (await request.get(`${api()}/alerts/purchase-sharing`)).json()).sharing.find((s: any) => s.person_id === id);

test('share fast food and grocery purchases with a partner', async ({ page, request, axe }, info) => {
  test.skip(info.project.name !== 'chromium', 'one desktop run covers the form');
  const people = (await (await request.get(`${api()}/people`)).json()).people;
  const [me, partner] = people;
  const before = await sharing(request, me.id);
  try {
    await page.goto('/settings?section=notifications');
    const panel = page.locator('section', { has: page.getByRole('heading', { name: `Share ${me.name}’s purchases` }) });
    await expect(panel).toBeVisible();
    await expect(panel).toContainText(`${partner.name} gets a notification`);
    await panel.getByRole('checkbox', { name: 'Fast food' }).check();
    await panel.getByLabel('Also count these merchants as fast food').fill('Burger Spot\nburger spot');
    await panel.getByRole('checkbox', { name: 'Groceries' }).check();
    await axe.check(page);
    await panel.getByRole('button', { name: 'Save changes' }).click();
    await expect(panel.getByText('Purchase sharing saved.')).toBeVisible();
    await expect(panel.getByRole('button', { name: 'Save changes' })).toBeDisabled();
    const saved = await sharing(request, me.id);
    expect(saved).toMatchObject({ recipient_id: partner.id, fast_food: true, groceries: true, extra_fast_food: ['Burger Spot'] });
    expect(saved.enabled_at).toBeTruthy();

    await page.reload();
    await expect(panel.getByLabel('Also count these merchants as fast food')).toHaveValue('Burger Spot');
    await panel.getByRole('checkbox', { name: 'Fast food' }).uncheck();
    await panel.getByRole('checkbox', { name: 'Groceries' }).uncheck();
    await panel.getByRole('button', { name: 'Save changes' }).click();
    await expect(panel.getByText('Purchase sharing saved.')).toBeVisible();
    expect(await sharing(request, me.id)).toMatchObject({ fast_food: false, groceries: false });
  } finally {
    await request.put(`${api()}/alerts/purchase-sharing/${me.id}`, { data: { recipient_id: before.recipient_id, fast_food: before.fast_food, groceries: before.groceries, extra_fast_food: before.extra_fast_food, extra_groceries: before.extra_groceries } });
  }
});
