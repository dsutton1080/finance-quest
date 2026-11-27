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
    await expect(page.getByText(`1 of ${queue.length} reviewed`)).toBeVisible();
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
  // The page only writes ?month= when it falls back from an empty current month.
  const current = await page.evaluate(() => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; });
  await expect(page).toHaveURL(month === current ? /\/cleanup$/ : new RegExp(`/cleanup\\?month=${month}`));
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
  // Suggestions only count settled transactions, so pending ones can't make a candidate.
  const all=(await (await request.get(`${api}/transactions?limit=500&person=${person}`)).json()).transactions;
  const rules=await (await request.get(`${api}/flow-rules`)).json();
  const groups=new Map<string,any[]>();
  for(const t of all) { const name=t.merchant_name || t.name; if(!t.pending && !t.flow_override && t.amount>0) groups.set(name,[...(groups.get(name)||[]),t]); }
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
    await page.route('**/cleanup-queue?*', async route => {
      const response = await route.fetch();
      const body = await response.json();
      await route.fulfill({response, json:{...body, items:body.items.slice(0,5)}});
    });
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

test('batch review removes a repeated merchant and undo restores it', async ({page, request}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const transactions = (await (await request.get(`${api}/transactions?limit=500&person=${person}`)).json()).transactions;
  const months = [...new Set(transactions.map((t:any) => t.date.slice(0,7)))];
  let chosen: {month:string; item:any; count:number} | undefined;
  for (const month of months) {
    const items = (await (await request.get(`${api}/cleanup-queue?month=${month}&person=${person}&limit=200`)).json()).items;
    const item = items.find((x:any) => x.reason === 'unreviewed' && items.filter((y:any) => y.merchant_key === x.merchant_key && y.reason === x.reason).length > 1);
    if (item) { chosen = {month, item, count:items.filter((y:any) => y.merchant_key === item.merchant_key && y.reason === item.reason).length}; break; }
  }
  test.skip(!chosen, 'Need repeated routine merchant in seeded cleanup queue');
  const before = (await (await request.get(`${api}/cleanup-queue?month=${chosen!.month}&person=${person}&limit=200`)).json()).items;
  try {
    await page.goto(`/cleanup?month=${chosen!.month}`);
    await page.getByRole('button',{name:/^Routine ·/}).click();
    const routine = before.filter((x:any) => x.reason === 'unreviewed');
    for (let i=0; i<routine.findIndex((x:any) => x.transaction_id === chosen!.item.transaction_id); i++) await page.getByRole('button',{name:'Skip'}).click();
    const button = page.getByRole('button', {name: new RegExp(`Looks right \\+ ${chosen!.count - 1} more from`)});
    await button.click();
    await expect(page.getByRole('status')).toContainText('Marked reviewed');
    await expect.poll(async () => (await (await request.get(`${api}/cleanup-queue?month=${chosen!.month}&person=${person}&limit=200`)).json()).items.filter((x:any) => x.merchant_key === chosen!.item.merchant_key && x.reason === chosen!.item.reason).length).toBe(0);
    await page.getByRole('button',{name:'Undo'}).click();
    await expect.poll(async () => (await (await request.get(`${api}/cleanup-queue?month=${chosen!.month}&person=${person}&limit=200`)).json()).items.filter((x:any) => x.merchant_key === chosen!.item.merchant_key && x.reason === chosen!.item.reason).length).toBe(chosen!.count);
  } finally {
    const after = (await (await request.get(`${api}/cleanup-queue?month=${chosen!.month}&person=${person}&limit=200`)).json()).items;
    for (const item of before.filter((x:any) => !after.some((y:any) => y.transaction_id === x.transaction_id))) await request.patch(`${api}/transactions/${item.transaction_id}/reviewed`, {data:{reviewed:false}});
  }
});

test('quick answer marks an external transfer reviewed with its selected flow', async ({page, request}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const transactions = (await (await request.get(`${api}/transactions?limit=500&person=${person}`)).json()).transactions;
  const months = [...new Set(transactions.map((t:any) => t.date.slice(0,7)))];
  let chosen: {month:string; item:any} | undefined;
  for (const month of months) {
    const items = (await (await request.get(`${api}/cleanup-queue?month=${month}&person=${person}&limit=200`)).json()).items;
    const item = items.find((x:any) => x.reason === 'external_transfer_out');
    if (item) { chosen = {month,item}; break; }
  }
  test.skip(!chosen, 'Need external transfer in seeded cleanup queue');
  try {
    await page.goto(`/cleanup?month=${chosen!.month}`);
    await page.getByRole('button',{name:/^Needs a decision ·/}).click();
    const queue = (await (await request.get(`${api}/cleanup-queue?month=${chosen!.month}&person=${person}&limit=200`)).json()).items;
    const choices = queue.filter((x:any) => ['rule_flagged','uncategorized','other_inflow','external_transfer_out','peer_payment','unmatched_transfer','split_merchant'].includes(x.reason));
    for (let i=0; i<choices.findIndex((x:any) => x.transaction_id === chosen!.item.transaction_id); i++) await page.getByRole('button',{name:'Skip'}).click();
    await page.getByRole('button',{name:'Paid someone (spending)'}).click();
    await expect.poll(async () => (await (await request.get(`${api}/transactions?start=${chosen!.item.date}&end=${chosen!.item.date}&person=${person}`)).json()).transactions.find((t:any) => t.transaction_id === chosen!.item.transaction_id)).toMatchObject({flow_override:'spending'});
  } finally {
    await request.patch(`${api}/transactions/${chosen!.item.transaction_id}/flow`, {data:{flow:null,apply_to_merchant:false}});
    await request.patch(`${api}/transactions/${chosen!.item.transaction_id}/reviewed`, {data:{reviewed:false}});
  }
});

test('cleanup reason filters show current queue counts', async ({page, request}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const {month, items} = await cleanupMonth(request, person);
  const decision = items.filter((x:any) => ['rule_flagged','uncategorized','other_inflow','external_transfer_out','peer_payment','unmatched_transfer','split_merchant'].includes(x.reason)).length;
  const large = items.filter((x:any) => x.reason === 'large_unreviewed').length;
  await page.goto(`/cleanup?month=${month}`);
  await expect(page.getByRole('button',{name:`Needs a decision · ${decision}`})).toBeVisible();
  await expect(page.getByRole('button',{name:`Large · ${large}`})).toBeVisible();
  await expect(page.getByRole('button',{name:`Routine · ${items.length-decision-large}`})).toBeVisible();
  await expect(page.getByRole('button',{name:`All · ${items.length}`})).toBeVisible();
});

test('desktop queue selects a card and Enter reviews it', async ({page, request}, info) => {
  test.skip(info.project.name === 'mobile', 'Desktop-only layout');
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const { month, items } = await cleanupMonth(request, person, 2);
  const target = items[0];
  try {
    await page.setViewportSize({ width: 1200, height: 800 });
    await page.goto(`/cleanup?month=${month}`);
    const queue = page.getByRole('complementary', { name: 'Cleanup queue' });
    await expect(queue).toBeVisible();
    const cardTitle = page.locator('h2.line-clamp-1');
    const firstTitle = await cardTitle.textContent();
    const rows = queue.getByRole('button');
    await rows.last().click();
    await expect(cardTitle).not.toHaveText(firstTitle || '');
    await page.keyboard.press('Enter');
    await expect(page.getByText('1 of', { exact: false })).toBeVisible();
  } finally {
    await request.patch(`${api}/transactions/${target.transaction_id}/reviewed`, { data: { reviewed: false } });
  }
});

test('mobile cleanup actions stay above the mobile navigation', async ({page, request}) => {
  const api = process.env.TB_API_URL!;
  const person = (await (await request.get(`${api}/people`)).json()).people[0].id;
  const { month } = await cleanupMonth(request, person);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/cleanup?month=${month}`);
  const action = page.getByRole('button', { name: 'Looks right' }).last();
  await expect(action).toBeVisible();
  const box = await action.boundingBox();
  expect(box?.y).toBeLessThanOrEqual(844 - 64);
});
