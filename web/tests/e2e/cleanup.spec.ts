import { cleanupMonth, latestDataMonth, monthName, test, expect } from './helpers';

test('cleanup reviews and skips transactions', async ({page,request,axe}, info) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const { month, items: queue } = await cleanupMonth(request, person, 2);
  try {
    await page.goto(`/cleanup?month=${month}`);
    await expect(page.getByRole('button',{name:'Looks right'})).toBeVisible();
    await page.screenshot({path:`/tmp/fq-phase4b/cleanup-${info.project.name}.png`});
    await axe.check(page);
    await page.getByRole('button',{name:'Skip'}).click();
    await expect(page.getByText(`2 of ${queue.length}`)).toBeVisible();
    await page.getByRole('button',{name:'Looks right'}).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?start=${queue[1].date}&end=${queue[1].date}&person=${person}`)).json()).transactions.find((t:any)=>t.transaction_id===queue[1].transaction_id)?.reviewed_at).toBeTruthy();
  } finally { await request.patch(`${api}/transactions/${queue[1].transaction_id}/reviewed`,{data:{reviewed:false}}); }
});

test('dashboard falls back to the latest month with data and links to cleanup', async ({page, request, axe}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const month = await latestDataMonth(request, person);
  await page.goto('/');
  const card = page.getByRole('region', {name:'Data health'});
  await expect(card).toBeVisible();
  await expect(card.getByRole('heading')).toContainText(monthName(month));
  await expect(card.locator('p').first()).toContainText(/\d+/);
  await page.screenshot({path:`/tmp/fq-phase4b/dashboard-${test.info().project.name}.png`});
  await axe.check(page);
  await card.getByRole('link', {name:/Review/}).click();
  await expect(page).toHaveURL(new RegExp(`/cleanup\\?month=${month}`));
});

test('cleanup defaults to the latest month with data', async ({page, request}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const month = await latestDataMonth(request, person);
  await page.goto('/cleanup');
  await expect(page.getByRole('heading', { name: `Clean up ${monthName(month)}` })).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`/cleanup\\?month=${month}`));
});

test('fix counts as marks the item reviewed', async ({page,request}) => {
  const api=process.env.TB_API_URL!;
  const person=(await (await request.get(`${api}/people`)).json()).people[0].id;
  const { month, items: [item] } = await cleanupMonth(request, person);
  const txns=(await (await request.get(`${api}/transactions?start=${item.date}&end=${item.date}&person=${person}`)).json()).transactions;
  const txn=txns.find((t:any)=>t.transaction_id===item.transaction_id);
  try {
    await page.goto(`/cleanup?month=${month}`);
    await page.getByRole('button',{name:'Fix'}).click();
    const dialog=page.getByRole('dialog');
    await dialog.getByLabel('Counts as',{exact:true}).selectOption('internal');
    await dialog.getByRole('button',{name:'Save counts as'}).click();
    await expect.poll(async () => { const t=(await (await request.get(`${api}/transactions?start=${item.date}&end=${item.date}&person=${person}`)).json()).transactions.find((t:any)=>t.transaction_id===item.transaction_id); return [t?.flow_override, Boolean(t?.reviewed_at)]; }).toEqual(['internal', true]);
  } finally {
    await request.patch(`${api}/transactions/${item.transaction_id}/flow`,{data:{flow:txn.flow_override,apply_to_merchant:false}});
    await request.patch(`${api}/transactions/${item.transaction_id}/reviewed`,{data:{reviewed:false}});
  }
});

test('suggests and creates a flow rule', async ({page,request,axe}, info) => {
  const api=process.env.TB_API_URL!;
  const person=(await (await request.get(`${api}/people`)).json()).people[0].id;
  const all=(await (await request.get(`${api}/transactions?limit=500&person=${person}`)).json()).transactions;
  const rules=await (await request.get(`${api}/flow-rules`)).json();
  const groups=new Map<string,any[]>();
  for(const t of all) { const name=t.merchant_name || t.name; if(!t.flow_override && t.amount>0) groups.set(name,[...(groups.get(name)||[]),t]); }
  const candidates=[...groups.values()].filter(g=>g.length>=3 && !rules.some((r:any)=>r.merchant_normalized===(g[0].merchant_name || g[0].name).toLowerCase().trim()));
  const group=candidates[info.project.name==='mobile' ? 1 : 0];
  test.skip(!group, 'Need a merchant with three transactions and no flow rule');
  const chosen=group.slice(0,3); let key='';
  try {
    for(const t of chosen) expect((await request.patch(`${api}/transactions/${t.transaction_id}/flow`,{data:{flow:'internal',apply_to_merchant:false}})).ok()).toBeTruthy();
    const suggestions=(await (await request.get(`${api}/rule-suggestions?person=${person}`)).json()).suggestions;
    const suggestion=suggestions.find((s:any)=>s.kind==='flow_rule' && s.merchant===(group[0].merchant_name || group[0].name) && s.value==='internal');
    expect(suggestion).toBeTruthy(); key=suggestion.key;
    const { month } = await cleanupMonth(request, person, 5);
    await page.goto(`/cleanup?month=${month}`);
    for(let i=0;i<5;i++) await page.getByRole('button',{name:'Skip'}).click();
    await expect(page.getByRole('heading',{name:'Make it a rule?'})).toBeVisible();
    await page.screenshot({path:`/tmp/fq-phase4b/rules-${info.project.name}.png`});
    await axe.check(page);
    const suggestionRow=page.locator('div').filter({hasText: suggestion.merchant}).filter({has:page.getByRole('button',{name:'Create rule'})}).last();
    await suggestionRow.getByRole('button',{name:'Create rule'}).click();
    await expect.poll(async () => (await (await request.get(`${api}/flow-rules`)).json()).some((r:any)=>r.merchant_normalized===key)).toBe(true);
  } finally {
    if(key) await request.delete(`${api}/flow-rules/${encodeURIComponent(key)}`);
    for(const t of chosen) await request.patch(`${api}/transactions/${t.transaction_id}/flow`,{data:{flow:t.flow_override,apply_to_merchant:false}});
  }
});

test('skipped items can be reviewed again', async ({page, request}, info) => {
  await page.route('**/cleanup-queue?*', async route => {
    const response = await route.fetch();
    const body = await response.json();
    body.items = body.items.slice(0, 1);
    await route.fulfill({response, json: body});
  });
  await page.route('**/rule-suggestions?*', route => route.fulfill({json:{suggestions:[]}}));
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const { month } = await cleanupMonth(request, person);
  await page.goto(`/cleanup?month=${month}`);
  await page.getByRole('button',{name:'Skip'}).click();
  await expect(page.getByRole('heading',{name:'All caught up — 1 skipped'})).toBeVisible();
  await page.screenshot({path:`/tmp/fq-phase4b/done-${info.project.name}.png`});
  await page.getByRole('button',{name:'Review skipped'}).click();
  await expect(page.getByRole('button',{name:'Skip'})).toBeVisible();
});
