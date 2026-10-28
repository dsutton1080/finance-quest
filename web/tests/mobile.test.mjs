import test from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { join } from 'node:path';

const sourceRoot = new URL('../src/', import.meta.url);
function sourceFiles(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap(entry =>
    entry.isDirectory() ? sourceFiles(join(dir, entry.name)) : entry.name.endsWith('.tsx') ? [join(dir, entry.name)] : []);
}
test('mobile controls cannot regress below iOS Safari’s 16px zoom threshold', () => {
  const css = readFileSync(new URL('../src/index.css', import.meta.url), 'utf8');
  assert.match(css, /@media \(max-width: 767px\)[\s\S]*font-size: 16px/);
  for (const file of sourceFiles(sourceRoot.pathname)) {
    assert.doesNotMatch(readFileSync(file, 'utf8'), /text-\[10px\]/, file);
  }
});
const flow=await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/flow.js'));
const settings=await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/settings.js'));
for(const [period,now,start,end] of [
 ['month','2026-01-01T05:00:00Z','2025-12-01','2025-12-31'],
 ['last','2026-01-01T06:00:00Z','2025-12-01','2025-12-31'],
 ['last','2028-03-01T06:00:00Z','2028-02-01','2028-02-29'],
 ['three','2026-01-15T18:00:00Z','2025-11-01','2026-01-15'],
 ['year','2026-06-15T18:00:00Z','2026-01-01','2026-06-15'],
 ['twelve','2026-06-15T18:00:00Z','2025-07-01','2026-06-15'],
])test(`household calendar ${period} ${now}`,()=>assert.deepEqual(flow.flowPeriod(period,new Date(now)),{start,end}));
test('default period changes on the household seventh',()=>{assert.equal(flow.defaultFlowPeriod(new Date('2026-11-07T05:00Z')),'last');assert.equal(flow.defaultFlowPeriod(new Date('2026-11-07T06:00Z')),'month');});
for(const [start,end,expected] of [['2028-02-29','2028-03-01',true],['2026-02-29','2026-03-01',false],['2026-06-02','2026-06-01',false],['','2026-06-01',false]])test(`date validation ${start} ${end}`,()=>assert.equal(flow.validFlowRange({start,end}),expected));
test('friendly range handles same month and cross-year',()=>{assert.equal(flow.flowRangeLabel({start:'2026-10-01',end:'2026-10-26'}),'Oct 1–26, 2026');assert.equal(flow.flowRangeLabel({start:'2025-12-01',end:'2026-01-02'}),'Dec 1, 2025 – Jan 2, 2026');});
for(const scope of [{person:1},{person:null},{books:'business'}])test('drill-down retains complete filters '+JSON.stringify(scope),()=>{const url=new URL(flow.flowTransactionUrl({flows:['spending','card_payment_unlinked'],categories:['TRAVEL','FOOD_AND_DRINK']},{start:'2026-10-01',end:'2026-10-26'},scope),'http://test');assert.equal(url.pathname,'/transactions');assert.equal(url.searchParams.get('flows'),'spending,card_payment_unlinked');assert.equal(url.searchParams.get('categories'),'TRAVEL,FOOD_AND_DRINK');assert.equal(url.searchParams.get('start'),'2026-10-01');assert.equal(url.searchParams.get('end'),'2026-10-26');if('books'in scope){assert.equal(url.searchParams.get('books'),'business');assert(!url.searchParams.has('person'));}else assert.equal(url.searchParams.get('person'),scope.person===null?'together':'1');});
test('breakdown retains signed refunds, card payments and owner/investment movements',()=>{const rows=[{flows:['spending'],amount:100},{flows:['spending'],amount:-10},{flows:['card_payment_unlinked'],amount:20},{flows:['external_transfer_out'],amount:50},{flows:['investment'],amount:-5},{flows:['owner_draw'],amount:30}];const result=flow.splitFlowRows(rows);assert.deepEqual(result.spending,[rows[0],rows[2]]);assert.deepEqual(result.refunds,[rows[1]]);assert.deepEqual(result.movements,rows.slice(3));assert.equal(result.spending.reduce((n,r)=>n+r.amount,0)+result.refunds.reduce((n,r)=>n+r.amount,0),110);});
test('sync failures count as unhealthy even if the bank connection is ok',()=>{assert(settings.connectionNeedsAttention({status:'ok',last_sync_status:'error:OFFLINE'}));assert(settings.connectionNeedsAttention({status:'login_required',last_sync_status:'ok'}));assert(!settings.connectionNeedsAttention({status:'ok',last_sync_status:'ok'}));});
test('household health uses the oldest sync and discloses unsynced banks',()=>{const items=[{status:'ok',last_sync_status:'ok',last_sync_at:'2026-10-26T20:00Z'},{status:'ok',last_sync_status:'ok',last_sync_at:'2026-10-26T21:00Z'}];assert.equal(settings.connectionSummary(items).syncedThrough,items[0].last_sync_at);assert.deepEqual(settings.connectionSummary([...items,{status:'ok',last_sync_status:null,last_sync_at:null}]),{attention:0,missing:1,syncedThrough:null});});
test('sync labels follow household day across DST and UTC midnight',()=>{assert.equal(settings.syncLabel('2026-11-01T05:30:00Z',new Date('2026-11-02T05:00:00Z')),'Today, 12:30 AM');assert.equal(settings.syncLabel('2026-11-01T05:30:00Z',new Date('2026-11-02T07:00:00Z')),'Yesterday, 12:30 AM');assert.equal(settings.syncLabel(null),'Not synced yet');assert.equal(settings.syncLabel('invalid'),'Sync time unavailable');});
test('HTTP 200 sync and snapshot partial failures are not reported as all-success',()=>{assert.equal(settings.failedOperations({results:[{status:'ok'},{status:'error:LOGIN_REQUIRED'}]}),1);assert.equal(settings.failedOperations({refresh:[{status:'error:OFFLINE'}]}),1);assert.equal(settings.failedOperations({results:[{status:'ok'}]}),0);assert.equal(settings.failedOperations(null),0);});
test('private topic validation accepts allowed characters and blocks invalid/overlong values',()=>{for(const value of ['', 'fq-staging-test-abc_123', '-valid-', 'x'.repeat(120)])assert(settings.validNotificationTopic(value));for(const value of ['not valid','name/path','name.dot','x'.repeat(121)])assert(!settings.validNotificationTopic(value));});

const dashboard=await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/dashboard.js'));
test('Dashboard shares budget thresholds, including exactly 100 percent',()=>{
  for(const [pct,color] of [[null,'emerald'],[79.9,'emerald'],[80,'amber'],[99.9,'amber'],[100,'red'],[925.3,'red']])assert.equal(dashboard.budgetColor(pct),`bg-${color}-500`);
});
test('cash prefers current including zero, falls back to available, and preserves missing values',()=>{
  for(const [current,available,expected] of [[100,95,100],[0,95,0],[null,95,95],[null,null,null]])assert.equal(dashboard.accountBalance({type:'depository',current_balance:current,available_balance:available}),expected);
  assert.equal(dashboard.accountBalance({type:'investment',current_balance:null,available_balance:95}),null);
});
test('month comparison handles missing history, equal spending, and partial coverage',()=>{
  const report=(spending,start='2026-09-01',end='2026-10-26',partial=false)=>({start:'2026-09-01',end:'2026-09-26',totals:{spending},coverage:{start,end,partial}});
  assert.equal(dashboard.spendingComparison(report(100),report(120)),'$20.00 less than this point last month');
  assert.equal(dashboard.spendingComparison(report(130),report(120)),'$10.00 more than this point last month');
  assert.equal(dashboard.spendingComparison(report(120),report(120)),'Same spending as this point last month');
  assert.match(dashboard.spendingComparison(report(100),report(120,'2026-09-10','2026-10-26',true)),/partial history$/);
  for(const prior of [report(0,null,null,true),report(0,'2026-10-01','2026-10-26',true),report(0,'2026-08-01','2026-08-31',true)])assert.equal(dashboard.spendingComparison(report(100),prior),'No comparable history for this point last month');
});

const pages=await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/pages.js'));
for(const [due,today,group] of [
 ['2026-10-26','2026-10-26','Next 7 days'],
 ['2026-11-01','2026-10-26','Next 7 days'],
 ['2026-11-02','2026-10-26','Later'],
 ['2026-10-30','2026-10-01','Later this month'],
 ['2026-10-25','2026-10-26','Past projected date'],
 [null,'2026-10-26','Date unknown'],
 ['2026-11-07','2026-11-01','Next 7 days'],
 ['2028-03-01','2028-02-24','Next 7 days'],
 ['2027-01-02','2026-12-30','Next 7 days'],
])test(`recurring calendar group ${due} from ${today}`,()=>assert.equal(pages.chargeGroup(due,today),group));
test('current net worth includes only supported current balances and liability signs',()=>assert.deepEqual(pages.currentTotals([{type:'depository',current_balance:100},{type:'investment',current_balance:300},{type:'credit',current_balance:50},{type:'loan',current_balance:20},{type:'other',current_balance:999}]),{assets:400,liabilities:70,net:330,missing:0}));
test('missing net worth balances stay unavailable while zero and credit refunds remain valid',()=>{
 assert.deepEqual(pages.currentTotals([{type:'depository',current_balance:null}]),{assets:null,liabilities:null,net:null,missing:1});
 assert.deepEqual(pages.currentTotals([{type:'depository',current_balance:0},{type:'credit',current_balance:-10},{type:'investment',current_balance:null}]),{assets:0,liabilities:-10,net:10,missing:1});
 assert.deepEqual(pages.currentTotals([]),{assets:null,liabilities:null,net:null,missing:0});
});

const display=await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/display.js'));
for (const [raw,expected] of [
 ['AAA INSURANCE PAYMENT','AAA Insurance Payment'], ['ATM ACH TRANSFER LLC','ATM ACH Transfer LLC'],
 ['KindFund','KindFund'], ["McDonald's", "McDonald's"], ['KINDFUND','Kindfund'], ['PAYPAL *SHOP 123','Paypal *Shop 123'],
 ['AT&T PAYMENT N.A.','AT&T Payment N.A.'], ['', ''], ['12345','12345'], ['USPS / CVS','USPS / CVS'], ['AAA-ACH TRANSFER','AAA-ACH Transfer'],
]) test('display name '+raw,()=>assert.equal(display.displayName(raw),expected));
test('money masking covers zero, negative, missing and normal amounts',()=>{
 for(const n of [0,-123.45,1000,null,undefined])assert.equal(display.formatMoney(n,true),'•••••');
 assert.equal(display.formatMoney(-123.45,false),'-$123.45');assert.equal(display.formatMoney(0,false),'$0.00');assert.equal(display.formatMoney(null,false),'—');
});
test('money preference defaults off, persists, and tolerates unavailable storage',()=>{
 const values=new Map();globalThis.localStorage={getItem:k=>values.get(k),setItem:(k,v)=>values.set(k,v)};
 globalThis.window={dispatchEvent:()=>{}};
 assert.equal(display.balancesHidden(),false);display.setBalancesHidden(true);assert.equal(display.balancesHidden(),true);assert.equal(display.formatMoney(42),'•••••');
 display.setBalancesHidden(false);assert.equal(display.formatMoney(42),'$42.00');
 globalThis.localStorage={getItem:()=>{throw Error('denied')},setItem:()=>{throw Error('denied')}};assert.equal(display.balancesHidden(),false);display.setBalancesHidden(true);
 delete globalThis.localStorage;delete globalThis.window;
});
test('chat display masks dollar amounts without changing surrounding markdown',()=>{
 const raw='**Saved $3,000.50** / -$900 and USD 14.25; $2k next.';
 assert.equal(display.maskMoneyText(raw,true),'**Saved •••••** / ••••• and •••••; ••••• next.');assert.equal(display.maskMoneyText(raw,false),raw);
});
test('balance freshness uses oldest timestamp and warns on age and connection status',()=>{
 const now=Date.parse('2026-10-26T20:00Z');
 assert.deepEqual(display.balanceFreshness([{balance_updated_at:'2026-10-26T18:00:00',item_status:'ok'}],now),{label:'Updated 2h ago',warning:false});
 assert.match(display.balanceFreshness([{balance_updated_at:'2026-10-25T18:00Z'}],now).label,/stale/);
 assert.match(display.balanceFreshness([{balance_updated_at:null,item_status:'login_required'}],now).label,/connection needs attention/);
 assert.equal(display.balanceFreshness([{balance_updated_at:'invalid'}],now).label,'Balance update time unavailable');
});

const { installAskViewport } = await import(pathToFileURL(process.env.FQ_HELPERS_DIR+'/askViewport.js'));
test('Ask viewport handles keyboard panning, batches events, and restores all state/listeners',()=>{
 const attrs=new Map([['data-ask-keyboard','prior']]);
 const props=new Map([['--vv-top',['7px','important']]]);
 const root={getAttribute:k=>attrs.get(k)??null,setAttribute:(k,v)=>attrs.set(k,v),removeAttribute:k=>attrs.delete(k),toggleAttribute:(k,on)=>on?attrs.set(k,''):attrs.delete(k),style:{getPropertyValue:k=>props.get(k)?.[0]??'',getPropertyPriority:k=>props.get(k)?.[1]??'',setProperty:(k,v,p='')=>props.set(k,[v,p]),removeProperty:k=>props.delete(k)}};
 const viewport=Object.assign(new EventTarget(),{height:844,offsetTop:0});
 const media=Object.assign(new EventTarget(),{matches:true});
 const win=Object.assign(new EventTarget(),{innerHeight:844,scrollX:0,scrollY:0,visualViewport:viewport,matchMedia:()=>media,scrollTo:()=>{win.scrollX=win.scrollY=0;}});
 const doc=Object.assign(new EventTarget(),{documentElement:root});
 const frames=new Map();let id=0;
 const flush=()=>{const pending=[...frames.values()];frames.clear();pending.forEach(fn=>fn());};
 Object.assign(globalThis,{window:win,document:doc,requestAnimationFrame:fn=>{frames.set(++id,fn);return id;},cancelAnimationFrame:n=>frames.delete(n)});
 try {
  const cleanup=installAskViewport();
  assert(attrs.has('data-ask-mobile'));assert(!attrs.has('data-ask-keyboard'));assert.equal(props.get('--vv-height')[0],'844px');
  viewport.height=480;viewport.offsetTop=180;win.scrollY=120;
  viewport.dispatchEvent(new Event('resize'));viewport.dispatchEvent(new Event('scroll'));win.dispatchEvent(new Event('scroll'));doc.dispatchEvent(new Event('focusin'));
  assert.equal(frames.size,1);flush();
  assert(attrs.has('data-ask-keyboard'));assert.equal(win.scrollY,0);assert.equal(props.get('--vv-height')[0],'480px');assert.equal(props.get('--vv-top')[0],'180px');
  viewport.height=724;viewport.offsetTop=0;viewport.dispatchEvent(new Event('resize'));flush();assert(!attrs.has('data-ask-keyboard'),'120px browser chrome must not count as keyboard');
  media.matches=false;media.dispatchEvent(new Event('change'));flush();assert(!attrs.has('data-ask-mobile'));assert(!props.has('--vv-height'));
  media.matches=true;media.dispatchEvent(new Event('change'));flush();assert(attrs.has('data-ask-mobile'));
  viewport.dispatchEvent(new Event('scroll'));cleanup();assert.equal(frames.size,0);
  assert(!attrs.has('data-ask-mobile'));assert.equal(attrs.get('data-ask-keyboard'),'prior');assert.deepEqual(props.get('--vv-top'),['7px','important']);assert(!props.has('--vv-height'));
  for(const target of [viewport,win,doc,media])for(const name of ['resize','scroll','focusin','change'])target.dispatchEvent(new Event(name));
  assert.equal(frames.size,0,'every listener must be removed');
 } finally { for(const key of ['window','document','requestAnimationFrame','cancelAnimationFrame'])delete globalThis[key]; }
});
