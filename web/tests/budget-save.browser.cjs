/* Staging-only regression: all API traffic is fulfilled in the browser. No DB needed. */
const { chromium } = require('/home/user/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const assert = require('assert/strict');
const fs = require('fs');
(async () => {
  const browser = await chromium.launch({ chromiumSandbox: false });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()); });
  await page.addInitScript(() => localStorage.setItem('fq.me', '1'));
  let release;
  await page.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (url.hostname !== '127.0.0.1') return route.abort();
    if (url.port === '18442' && request.method() === 'GET') return route.continue();
    if (url.port !== '18441') return route.abort();
    let body = {};
    if (url.pathname === '/people') body = { people: [{ id: 1, name: 'User 1', color: '#d97d22' }, { id: 2, name: 'User 2', color: '#7c6cf0' }] };
    if (url.pathname === '/settings') body = { business_label: 'Business' };
    if (url.pathname === '/items') body = { items: [] };
    if (url.pathname === '/categories') body = { categories: [] };
    if (url.pathname === '/budgets') body = { month: '2026-10', unbudgeted_spend: 0, budgets: [{ category: 'FOOD_AND_DRINK', label: 'Food & Drink', monthly_limit: 100, spent: 25, remaining: 75, pct: 25 }] };
    if (request.method() === 'PUT') {
      assert.equal(url.pathname, '/budgets/FOOD_AND_DRINK');
      assert.equal(url.searchParams.get('person'), '1');
      await new Promise(resolve => { release = resolve; });
    } else assert.equal(request.method(), 'GET');
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto('http://127.0.0.1:18442/budgets');
  const edit = page.getByRole('button', { name: 'Edit Food & Drink budget', exact: true });
  await edit.click();
  await page.getByRole('spinbutton', { name: 'Limit for Food & Drink', exact: true }).fill('180');
  const pending = page.waitForRequest(r => r.method() === 'PUT');
  await page.getByRole('button', { name: 'Save limit', exact: true }).click();
  await pending;
  await page.keyboard.press('Escape');
  assert(await edit.isDisabled(), 'cannot reopen Edit during a pending save');
  assert.equal(typeof release, 'function'); release();
  await page.waitForFunction(() => { const node = document.querySelector('[aria-label="Edit Food & Drink budget"]'); return node && !node.disabled; });
  assert(await edit.isEnabled());
  assert.deepEqual(errors, []);
  fs.writeFileSync(process.env.FQ_RESULT || '../verification/budget-save-regression.json', JSON.stringify({ count: 1, passed: true, errors, realWrites: 0 }));
  await browser.close();
  console.log('Delayed budget-save guard passed; zero real API requests or DB writes');
})().catch(error => { console.error(error); process.exit(1); });
