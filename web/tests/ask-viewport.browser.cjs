// Run with FQ_URL=http://127.0.0.1:8440 node tests/ask-viewport.browser.cjs.
// Only GET requests reach the API. All chat/history responses are fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium, webkit, devices } = require('/home/user/.npm/_npx/e41f203b7505f1fb/node_modules/playwright');
const base = process.env.FQ_URL || 'http://127.0.0.1:5174';
const artifacts = process.env.FQ_ARTIFACTS || '/tmp/fq-ios-browser';
fs.mkdirSync(artifacts, { recursive: true });
const messages = Array.from({length: 30}, (_,i)=>({role:i%2?'assistant':'user',content:`Fixture turn ${i}: savings $3,000.50.\n\n`+'A useful finance answer. '.repeat(18),tools:[]}));
let groups = 0;
async function settle(page) { await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))); }
async function install(context) {
 await context.addInitScript(()=>{
  localStorage.setItem('fq.me','1');
  const vv = new EventTarget();
  window.__vv = {height: innerHeight, top:0};
  Object.defineProperties(vv,{height:{get:()=>window.__vv.height},offsetTop:{get:()=>window.__vv.top},width:{get:()=>innerWidth},offsetLeft:{get:()=>0},scale:{get:()=>1}});
  Object.defineProperty(window,'visualViewport',{configurable:true,get:()=>vv});
 });
 await context.route('**/*',async route=>{
  const req=route.request(), url=new URL(req.url());
  if (url.pathname==='/chat/conversations') return route.fulfill({json:{conversations:[{id:901,title:'Fixture history',person_id:1}]}});
  if (url.pathname==='/chat/conversations/901') return route.fulfill({json:{id:901,messages}});
  if (url.pathname==='/chat' && req.method()==='POST') {
   if (JSON.parse(req.postData()).message==='stop fixture') await new Promise(r=>setTimeout(r,800));
   return route.fulfill({contentType:'text/event-stream',body:'event: meta\ndata: {"conversation_id":901}\n\nevent: delta\ndata: {"text":"Fixture streamed $42 answer."}\n\nevent: done\ndata: {}\n\n'}).catch(()=>{});
  }
  if (!['GET','HEAD','OPTIONS'].includes(req.method())) throw Error(`Unexpected write blocked: ${req.method()} ${url.pathname}`);
  return route.continue();
 });
}
async function geometry(page) {
 return page.evaluate(()=>{
  const rect=s=>{const r=document.querySelector(s).getBoundingClientRect();return {top:r.top,bottom:r.bottom,height:r.height,left:r.left,right:r.right};};
  return {header:rect('#app-header'),composer:rect('.ask-page form'),input:rect('textarea'),nav:rect('.mobile-nav'),navDisplay:getComputedStyle(document.querySelector('.mobile-nav')).display,scroll:rect('[data-chat-scroll]'),top:visualViewport.offsetTop,height:visualViewport.height,docWidth:document.documentElement.scrollWidth,width:innerWidth,scrollY,locked:getComputedStyle(document.documentElement).overflow,font:getComputedStyle(document.querySelector('textarea')).fontSize};
 });
}
function assertVisible(g,keyboard) {
 assert(g.header.top>=g.top-1,JSON.stringify(g));assert(g.header.bottom<=g.top+g.height+1);
 assert(g.composer.top>=g.top-1);assert(g.composer.bottom<=g.top+g.height+1,JSON.stringify(g));
 assert(g.input.top>=g.top-1);assert(g.input.bottom<=g.top+g.height+1);assert(g.scroll.height>30);
 assert.equal(g.docWidth,g.width);assert.equal(g.locked,'hidden');assert.equal(g.scrollY,0);assert(parseFloat(g.font)>=16);
 assert.equal(g.navDisplay==='none',keyboard);
 if(!keyboard) assert(g.composer.bottom<=g.nav.top+1,'composer clears tab bar and home indicator');
}
async function mobile(browser,label) {
 const context=await browser.newContext({...devices['iPhone 13'],viewport:{width:390,height:844}});
 await install(context);
 const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.goto(base+'/ask');await page.locator('textarea').waitFor();await page.getByRole('tablist').waitFor();await settle(page);
 assert.equal(await page.locator('#app-header').evaluate(n=>getComputedStyle(n).paddingTop),'0px');
 for(const safe of [false,true]) {
  await page.addStyleTag({content:`#app-header { padding-top: ${safe?'calc(59px + min(8px, 59px))':'0px'} !important; } .mobile-nav { padding-bottom: ${safe?'34px':'0px'} !important; }`});
  await settle(page);assertVisible(await geometry(page),false);
  await page.getByRole('button',{name:'History',exact:true}).click();await page.getByRole('button',{name:/^Fixture history/}).click();await page.locator('[data-chat-scroll] .md').first().waitFor();await settle(page);
  assert(await page.locator('[data-chat-scroll]').evaluate(n=>n.scrollHeight>n.clientHeight));
  for(const [height,top] of [[508,0],[480,180],[460,220]]) {
   await page.locator('textarea').focus();
   await page.evaluate(({height,top})=>{
    __vv.height=height;__vv.top=top;
    // Allow programmatic document scrolling to mimic Safari focus panning.
    document.body.style.minHeight='1800px';window.scrollTo(0,120);
    window.dispatchEvent(new Event('scroll'));visualViewport.dispatchEvent(new Event('resize'));visualViewport.dispatchEvent(new Event('scroll'));
   },{height,top});await settle(page);
   await page.evaluate(()=>document.body.style.removeProperty('min-height'));await settle(page);
   assertVisible(await geometry(page),true);
   assert((await page.locator('.ask-page').innerText()).includes('asking as'));
   await page.locator('[data-chat-scroll]').evaluate(n=>{n.scrollTop=0;});await settle(page);
   await page.getByRole('button',{name:'Jump to latest',exact:false}).waitFor();
   const before=await page.locator('[data-chat-scroll]').evaluate(n=>n.scrollTop);
   await page.locator('textarea').fill('a multiline message\n'.repeat(20));await settle(page);
   assert((await geometry(page)).input.height<=144);
   assert.equal(await page.locator('[data-chat-scroll]').evaluate(n=>n.scrollTop),before,'resize preserves position when reading older turns');
   await page.getByRole('button',{name:'Jump to latest',exact:false}).click();
   assert(await page.locator('[data-chat-scroll]').evaluate(n=>n.scrollTop+n.clientHeight>=n.scrollHeight-2));
   await page.locator('textarea').fill('');await settle(page);
   await page.screenshot({path:path.join(artifacts,`${label}-${safe?'safe':'plain'}-${height}.png`)});
   groups++;
  }
  await page.evaluate(()=>{__vv.height=844;__vv.top=0;visualViewport.dispatchEvent(new Event('resize'));});await settle(page);assertVisible(await geometry(page),false);groups++;
 }
 await page.getByRole('button',{name:'Hide balances'}).click();
 assert(!(await page.locator('[data-chat-scroll]').innerText()).includes('$3,000.50'));
 await page.locator('textarea').fill('stream fixture');await page.getByRole('button',{name:'Send',exact:true}).click();
 await page.locator('[data-chat-scroll]').getByText('Fixture streamed ••••• answer.',{exact:true}).waitFor();
 await page.locator('textarea').fill('stop fixture');await page.getByRole('button',{name:'Send',exact:true}).click();await page.getByRole('button',{name:'Stop',exact:true}).click();await page.getByRole('button',{name:'Send',exact:true}).waitFor();groups++;
 // Exit while the viewport is still panned/keyboard open, using SPA navigation.
 await page.evaluate(()=>{__vv.height=480;__vv.top=180;visualViewport.dispatchEvent(new Event('resize'));});await settle(page);
 await page.getByRole('link',{name:'Finance Quest',exact:true}).click();await page.locator('.dash-grid').waitFor();await settle(page);
 assert.equal(await page.evaluate(()=>document.documentElement.hasAttribute('data-ask-mobile')),false);
 assert.equal(await page.evaluate(()=>document.documentElement.style.getPropertyValue('--vv-top')),'');
 assert.equal(await page.locator('.app-shell').evaluate(n=>getComputedStyle(n).position),'static');
 assert.equal(await page.locator('.mobile-nav').evaluate(n=>getComputedStyle(n).display),'grid');
 await page.evaluate(()=>{__vv.height=844;__vv.top=0;visualViewport.dispatchEvent(new Event('resize'));});await settle(page);
 await page.evaluate(()=>window.scrollTo(0,200));await settle(page);assert(await page.evaluate(()=>scrollY>0));groups++;
 await page.goto(base+'/ask');await page.locator('textarea').waitFor();await settle(page);
 await page.setViewportSize({width:1280,height:900});await settle(page);
 assert.equal(await page.evaluate(()=>document.documentElement.hasAttribute('data-ask-mobile')),false);
 assert.equal(await page.locator('.app-shell').evaluate(n=>getComputedStyle(n).position),'static');
 await page.setViewportSize({width:390,height:844});await settle(page);assertVisible(await geometry(page),false);groups++;
 assert.deepEqual(errors,[]);await context.close();
}
async function pages(browser) {
 const context=await browser.newContext({viewport:{width:390,height:844}});await install(context);const page=await context.newPage();
 const metrics=[];
 for(const url of (process.env.FQ_BASELINE?[process.env.FQ_BASELINE,base]:[base]))for(const safe of [false,true])for(const [route,selector] of [['/','.dash-grid'],['/transactions','.txn-tools'],['/flow','.flow-page']]) {
  await page.goto(url+route);await page.locator(selector).waitFor();await page.getByRole('tablist').waitFor();
  // Baseline gets the old inset; fixed header intentionally gains eight pixels.
  await page.addStyleTag({content:`#app-header { padding-top: ${safe?(url===process.env.FQ_BASELINE?'59':'67'):'0'}px !important; } .mobile-nav {padding-bottom:${safe?34:0}px !important;}`});await settle(page);
  const m=await page.evaluate(()=>{
   const h=document.querySelector('#app-header'), main=document.querySelector('main'),nav=document.querySelector('.mobile-nav'),tools=document.querySelector('.txn-tools');
   return {headerHeight:h.offsetHeight,mainTop:main.getBoundingClientRect().top,padding:getComputedStyle(main).padding,navHeight:nav.offsetHeight,width:document.documentElement.scrollWidth,locked:document.documentElement.hasAttribute('data-ask-mobile'),toolbarTop:tools?getComputedStyle(tools).top:null};
  });
  assert.equal(m.width,390);assert(!m.locked);if(m.toolbarTop)assert(Math.abs(parseFloat(m.toolbarTop)-m.headerHeight)<1);
  await page.evaluate(()=>window.scrollTo(0,300));await settle(page);
  if(route==='/transactions')assert(Math.abs(await page.locator('.txn-tools').evaluate(n=>n.getBoundingClientRect().top)-m.headerHeight)<1,'sticky toolbar clears header');
  metrics.push({url,safe,route,...m});groups++;
 }
 if(process.env.FQ_BASELINE)for(const current of metrics.filter(m=>m.url===base)) {
  const old=metrics.find(m=>m.url===process.env.FQ_BASELINE&&m.safe===current.safe&&m.route===current.route);
  assert.equal(current.headerHeight-old.headerHeight,current.safe?8:0);
  assert.equal(current.mainTop-old.mainTop,current.safe?8:0);
  for(const key of ['padding','navHeight','width'])assert.equal(current[key],old[key]);
 }
 fs.writeFileSync(path.join(artifacts,'other-pages.json'),JSON.stringify(metrics,null,2));await context.close();
}
(async()=>{
 const browser=await chromium.launch({chromiumSandbox:false});
 try {await mobile(browser,'chromium');await pages(browser);}finally{await browser.close();}
 if(fs.existsSync(webkit.executablePath())) {const b=await webkit.launch();try{await mobile(b,'webkit');}finally{await b.close();}}
 else console.log('WebKit unavailable: executable is not installed.');
 console.log(`PASS: ${groups} mobile keyboard/route/page groups (${base}).`);
})().catch(e=>{console.error(e);process.exitCode=1;});
