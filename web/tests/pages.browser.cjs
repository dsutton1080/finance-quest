// Read-only mobile regression: all writes and non-loopback requests are blocked.
// FQ_WEB/FQ_API point at staging or production; only GET responses are intercepted.
const {chromium}=require('/home/user/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const fs=require('fs'),assert=require('node:assert/strict');
const base=process.env.FQ_WEB||'http://127.0.0.1:18442', api=process.env.FQ_API||'http://127.0.0.1:18441';
const out=process.env.FQ_OUT||'../verification/staging';fs.mkdirSync(out,{recursive:true});
const usd=n=>n==null?'—':new Intl.NumberFormat('en-US',{style:'currency',currency:'USD'}).format(n);
const pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{
 const browser=await chromium.launch({chromiumSandbox:false});const p=await browser.newPage({viewport:{width:390,height:844}});
 p.setDefaultTimeout(10000);p.setDefaultNavigationTimeout(15000);
 const errors=[],checks=[],writes=[],ranges={};let intercept=null,expectedError=false;
 p.on('pageerror',e=>errors.push(String(e)));p.on('console',m=>{if(m.type()==='error'&&!expectedError)errors.push(m.text())});
 await p.addInitScript(()=>localStorage.setItem('fq.me','1'));
 await p.route('**/*',async route=>{const req=route.request(),u=new URL(req.url());if(!['localhost','127.0.0.1'].includes(u.hostname)||req.method()!=='GET'){writes.push(req.method()+' '+u.pathname);return route.abort();}if(intercept&&u.origin===new URL(api).origin&&await intercept(route,u))return;return route.continue();});
 const get=async(path,query='')=>(await p.request.get(api+path+query)).json();
 const ready=async()=>{await p.waitForTimeout(100);await p.waitForLoadState('networkidle');await p.waitForFunction(()=>!document.querySelector('main')?.innerText.includes('Loading…')&&!document.querySelector('main')?.innerText.includes('Updating'));};
 const check=(name,fn)=>{fn();checks.push(name);};
 const scopeQuery=tab=>tab==='Business'?'?books=business':tab==='Together'?'':'?person='+(tab==='User 1'?1:2);
 async function go(path,tab='User 1'){await p.goto(base+path);await p.getByRole('tab',{name:tab,exact:true}).click();await ready();}
 async function fits(){const size=await p.evaluate(()=>({w:document.documentElement.scrollWidth,small:[...document.querySelectorAll('main button,main summary,dialog button')].filter(e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden').filter(e=>{const r=e.getBoundingClientRect();return r.height<44||r.width<44;}).map(e=>e.textContent)}));assert(size.w<=390,'horizontal overflow');assert.deepEqual(size.small,[],'touch target under 44px');}
 for(const tab of ['User 1','User 2','Together','Business']){console.log('Checking',tab);
  const query=scopeQuery(tab);
  await go('/recurring',tab);const source=await get('/recurring',query+(query?'&':'?')+'include_ignored=true');
  const active=source.streams.filter(s=>s.user_status!=='ignored'&&s.is_active&&s.status!=='possibly_cancelled');
  checks.push(tab+' recurring active rows');
  assert.equal(await p.locator('[data-stream-row]:visible').count(),active.length);await fits();
  // Every existing item remains accessible, including ignored and inactive streams.
  const summaries=p.locator('main summary').filter({hasText:/^(Inactive or overdue|Ignored)/});for(let i=0;i<await summaries.count();i++)await summaries.nth(i).click();
  check(tab+' all recurring capabilities reachable',()=>{});assert.equal(await p.locator('[data-stream-row]:visible').count(),source.streams.length);
  if(source.streams.length){const trigger=p.locator('[data-stream-row]:visible').first();const id=await trigger.getAttribute('data-stream-row');await trigger.click();await p.getByRole('dialog').waitFor();const dialog=p.getByRole('dialog');const text=await dialog.innerText();assert(text.includes('Plaid')||text.includes('Local detection'));assert(text.includes('Ignore')||text.includes('Restore'));await fits();
   const buttons=dialog.locator('button');await buttons.last().focus();await p.keyboard.press('Tab');assert.equal(await buttons.first().evaluate(e=>e===document.activeElement),true);await p.keyboard.press('Shift+Tab');assert.equal(await buttons.last().evaluate(e=>e===document.activeElement),true);
   await p.keyboard.press('Escape');assert.equal(await p.getByRole('dialog').count(),0);assert.equal(await p.locator(`[data-stream-row="${id}"]`).evaluate(e=>e===document.activeElement),true);
   await trigger.click();await dialog.getByRole('button',{name:/^Close /}).click();assert.equal(await dialog.count(),0);
   await trigger.click();await p.mouse.click(2,2);assert.equal(await dialog.count(),0);checks.push(tab+' sheet focus, Tab wrap, Escape, button and scrim');
  }
  await go('/networth',tab);const accounts=(await get('/accounts',query)).accounts;const known=accounts.filter(a=>['depository','investment','credit','loan'].includes(a.type)&&a.current_balance!=null);const total=known.length?known.reduce((n,a)=>n+(['credit','loan'].includes(a.type)?-a.current_balance:a.current_balance),0):null;
  assert.equal(await p.locator('[data-current-net]').innerText(),usd(total));checks.push(tab+' current net worth reconciles');
  ranges[tab]=[];
  for(const days of [30,90,365]){const response=p.waitForResponse(r=>new URL(r.url()).pathname==='/networth'&&new URL(r.url()).searchParams.get('days')===String(days));await p.getByRole('button',{name:new RegExp('^'+days+'d')}).click();const data=await(await response).json();await ready();const chart=p.getByRole('img',{name:new RegExp('^'+days+'-day net worth chart')});if(data.comparable_series.length>=2)await chart.waitFor();assert((await p.locator('[data-comparable-change]').innerText()).includes(usd(data.comparable_change)));assert((await p.locator('main').innerText()).includes(days+'-day window'));const axis=await p.locator('.recharts-xAxis').count() ? await p.locator('.recharts-xAxis').textContent() : null;ranges[tab].push({days,window_start:data.window_start,axis,points:data.comparable_series.length});await fits();}
  assert.equal(new Set(ranges[tab].map(x=>x.window_start)).size,3);if(ranges[tab].every(x=>x.axis))assert.equal(new Set(ranges[tab].map(x=>x.axis)).size,3);checks.push(tab+' three net worth ranges change chart window');
  const accountGroups=p.locator('main section').filter({has:p.getByRole('heading',{name:'Accounts',exact:true})}).locator('summary');for(let i=0;i<await accountGroups.count();i++)await accountGroups.nth(i).click();assert.equal(await p.locator('main ul.sm\\:hidden li:visible').count(),accounts.length);await fits();checks.push(tab+' account groups retain every account');
  await p.getByText('About these numbers',{exact:false}).click();await fits();
  await go('/recap',tab);const month=await p.getByLabel('Recap month').inputValue(),recap=await get('/recap',query+(query?'&':'?')+'month='+month);
  assert.equal(await p.getByRole('region',{name:'Three monthly highlights'}).count(),1);
  for(const [title,rows] of [['Top categories',recap.top_categories],['Top merchants',recap.top_merchants]]){const section=p.locator('main section').filter({has:p.getByRole('heading',{name:title,exact:true})});assert.equal(await section.locator('li').count(),Math.min(3,rows.length));if(rows.length>3){await section.getByRole('button',{name:/Show all/}).click();assert.equal(await section.locator('li').count(),rows.length);await section.getByRole('button',{name:/Show fewer/}).click();} }
  const folds=p.locator('main summary');for(let i=0;i<await folds.count();i++)await folds.nth(i).click();await fits();checks.push(tab+' recap rankings and all detail sections expand');
  await go('/budgets',tab);await fits();checks.push(tab+' budgets layout');
 }
 // Observe every DOM commit while delayed old/new period requests finish out of order.
 async function observe(selector,forbidden){await p.evaluate(({selector,forbidden})=>{window.__stale=[];window.__observer?.disconnect();window.__observer=new MutationObserver(()=>{const t=document.querySelector(selector)?.innerText||'';if(t.includes(forbidden))window.__stale.push(t);});window.__observer.observe(document.querySelector('main'),{subtree:true,childList:true,characterData:true});},{selector,forbidden});}
 async function noStale(name){await pause(900);check(name,()=>{});assert.deepEqual(await p.evaluate(()=>window.__stale),[]);await p.evaluate(()=>window.__observer.disconnect());}
 for(const tab of ['User 1','User 2','Together']){
  await go('/budgets',tab);let requests=0;
  intercept=async(r,u)=>{if(u.pathname!=='/budgets')return false;const n=++requests;const response=await r.fetch();const data=await response.json();data.unbudgeted_spend=n===1?987654.32:123456.78;await pause(n===1?700:100);await r.fulfill({response,json:data});return true;};
  await p.getByRole('button',{name:'Previous month'}).click();await p.getByText('Updating budgets…').waitFor();assert.equal(await p.getByText(/Unbudgeted spending:/).count(),0);
  await observe('main',usd(987654.32));await p.getByRole('button',{name:'Previous month'}).click();await p.getByText('123,456.78',{exact:false}).first().waitFor();await ready();assert((await p.locator('main').innerText()).includes(usd(123456.78)));await noStale(tab+' budgets drop out-of-order month');intercept=null;
 }
 // Business month picker has identical guarantees.
 await go('/budgets','Business');let n=0;intercept=async(r,u)=>{if(u.pathname!=='/business/profit-and-loss')return false;const k=++n;const response=await r.fetch(),data=await response.json();data.expenses=k===1?987654.32:123456.78;await pause(k===1?700:100);await r.fulfill({response,json:data});return true;};
 const bm=p.locator('input[type=month]');await bm.fill('2026-08');await observe('main',usd(987654.32));await bm.fill('2026-07');await p.getByText('123,456.78',{exact:false}).first().waitFor();await ready();assert((await p.locator('main').innerText()).includes(usd(123456.78)));await noStale('Business budgets month guard');intercept=null;
 // Net Worth: hide old chart and comparable figures immediately; current totals remain.
 await go('/networth');intercept=async(r,u)=>{if(u.pathname!=='/networth')return false;const response=await r.fetch(),data=await response.json();const old=u.searchParams.get('days')==='30';data.comparable_change=old?987654.32:123456.78;await pause(old?700:100);await r.fulfill({response,json:data});return true;};
 await p.getByRole('button',{name:/^30d/}).click();await p.getByText('Updating range…').waitFor();assert.equal(await p.locator('[data-comparable-change]').count(),0);assert.equal(await p.locator('.recharts-wrapper').count(),0);await observe('main',usd(987654.32));await p.getByRole('button',{name:/^365d/}).click();await p.locator('[data-comparable-change]').filter({hasText:'123,456.78'}).waitFor();await ready();assert((await p.locator('[data-comparable-change]').innerText()).includes(usd(123456.78)));await noStale('Net Worth delayed range guard');intercept=null;
 // Recap and Flow also replace figures with loading until the matching result arrives.
 for(const page of ['recap','flow']){await go('/'+page);let n=0;intercept=async(r,u)=>{if(u.pathname!=='/'+page)return false;const k=++n;const response=await r.fetch(),data=await response.json();data.totals.spending=k===1?987654.32:123456.78;await pause(k===1?700:100);await r.fulfill({response,json:data});return true;};
  if(page==='recap'){await p.getByLabel('Recap month').fill('2026-08');assert.equal(await p.getByRole('region',{name:'Three monthly highlights'}).count(),0);await observe('main',usd(987654.32));await p.getByLabel('Recap month').fill('2026-07');}
  else {await p.getByRole('button',{name:'Last month',exact:true}).click();assert.equal(await p.locator('[data-flow-value=spending]').count(),0);await observe('main',usd(987654.32));await p.getByLabel('Period',{exact:true}).selectOption('year');}
  await p.getByText('123,456.78',{exact:false}).first().waitFor();await ready();assert((await p.locator('main').innerText()).includes(usd(123456.78)));await noStale(page+' delayed period guard');intercept=null;
 }
 // Tax reports also hide old figures for a changed date range.
 await go('/business','Business');let taxN=0;intercept=async(r,u)=>{if(u.pathname!=='/business/profit-and-loss')return false;const k=++taxN,response=await r.fetch(),data=await response.json();data.expenses=k===1?987654.32:123456.78;await pause(k===1?700:100);await r.fulfill({response,json:data});return true;};
 await p.getByLabel('Tax report from').fill('2026-05-01');assert.equal(await p.getByText(/Business expenses:/).count(),0);await observe('main',usd(987654.32));await p.getByLabel('Tax report from').fill('2026-04-01');await p.getByText('123,456.78',{exact:false}).first().waitFor();await ready();await noStale('Tax range guard');intercept=null;
 // Scoped failures offer Retry. Net Worth requests fail independently.
 for(const [page,endpoint] of [['/recurring','/recurring'],['/recap','/recap'],['/budgets','/budgets'],['/networth','/networth'],['/networth','/accounts']]){
  expectedError=true;let failed=false;intercept=async(r,u)=>{if(u.pathname===endpoint&&!failed){failed=true;await r.fulfill({status:503,contentType:'application/json',body:'{"detail":"Offline test"}'});return true;}return false;};
  await go(page);await p.getByRole('alert').first().waitFor();if(page==='/networth'){if(endpoint==='/networth')assert.equal(await p.locator('[data-current-net]').count(),1);else assert.equal(await p.locator('[data-comparable-change]').count(),1);}
  intercept=null;await p.getByRole('button',{name:'Retry',exact:true}).first().click();await ready();assert.equal(await p.getByRole('alert').count(),0);expectedError=false;checks.push(page+' '+endpoint+' independent Retry');
 }
 // Empty reports remain compact and scoped on every tab.
 for(const tab of ['User 1','User 2','Together','Business']){
  intercept=async(r,u)=>{if(!['/recurring','/networth','/accounts','/recap'].includes(u.pathname))return false;const response=await r.fetch(),data=await response.json();
   if(u.pathname==='/recurring'){data.streams=[];data.summary={monthly_equivalent:0,active_count:0,unestimated_count:0};}
   if(u.pathname==='/accounts')data.accounts=[];
   if(u.pathname==='/networth'){data.series=[];data.comparable_series=[];data.coverage_changes=[];data.comparable_change=null;data.comparable_account_count=0;data.current_account_count=0;data.history_start=null;}
   if(u.pathname==='/recap'){for(const k of ['top_categories','top_merchants','unusual_charges','budgets','goals','new_recurring','price_increases'])data[k]=[];}
   await r.fulfill({response,json:data});return true;};
  await go('/recurring',tab);assert.equal(await p.locator('[data-stream-row]').count(),0);assert((await p.locator('main').innerText()).includes('No active recurring charges'));await fits();
  await go('/networth',tab);assert.equal(await p.locator('[data-current-net]').innerText(),'—');assert((await p.locator('main').innerText()).includes('No visible accounts'));await fits();
  await go('/recap',tab);assert((await p.locator('main').innerText()).includes('No spending this month'));assert.equal(await p.getByRole('button',{name:/Show all/}).count(),0);await fits();
  checks.push(tab+' empty recurring, net worth and recap');intercept=null;
 }
 // Dashboard has no date picker; its keyed scope remount must also discard old budgets.
 await go('/');intercept=async(r,u)=>{if(u.pathname!=='/dashboard')return false;const response=await r.fetch(),data=await response.json();if(u.searchParams.get('person')==='2'){data.sections.budgets.budgets=[{category:'TEST',label:'STALE SCOPE BUDGET',spent:100,monthly_limit:10,pct:100,remaining:-90}];await pause(600);}await r.fulfill({response,json:data});return true;};
 await p.getByRole('tab',{name:'User 2',exact:true}).click();await observe('main','STALE SCOPE BUDGET');await p.getByRole('tab',{name:'Together',exact:true}).click();await ready();await noStale('Dashboard budgets stale scope guard');intercept=null;
 await fits();assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
 fs.writeFileSync(out+'/regression.json',JSON.stringify({checks,count:checks.length,ranges,errors,writes},null,2));await browser.close();console.log(`${checks.length} mobile regression groups passed; no console errors, writes or overflow`);
})().catch(e=>{console.error(e);process.exit(1)});
