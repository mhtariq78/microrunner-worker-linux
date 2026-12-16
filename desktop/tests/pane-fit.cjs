
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const p = require('node:path');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.MR_BROWSER||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
 const page=await browser.newPage({viewport:{width:750,height:550}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('https://worker.test/**',route=>{
  const file=new URL(route.request().url()).pathname.slice(1)||'index.html';
  return route.fulfill({path:p.resolve(__dirname,'../dist',file)});
 });
 await page.addInitScript(()=>{
  const point={cpu_percent:42,memory_used_bytes:2*1024**3,memory_total_bytes:8*1024**3,receive_bps:9_000,send_bps:4_000,internet:'connected'};
  window.__TAURI_INTERNALS__={invoke:async(name)=>name==='worker_enrollment_lease'?{active:true}:{
   pairing:{linked:true,worker_id:'fixture',status:'Operational link: checking'},
   services:{rows:Array.from({length:36},(_,i)=>({id:'run-'+i,label:'Service '+i}))},runs:[],
   health:{last_heartbeat:'2026-12-15T10:51:37Z',uptime_seconds:120,accepted_jobs:0,errors:0,local:'2 GiB free',heartbeat_age_seconds:10},
   network:{profiles:[{id:'saved1',provider:'cloudflare'}],cloudflare:{running:false},tailscale:{error_phase:'local'}},
   system_indicators:{sample_age_seconds:4,latest:point,trend:[[10,point],[5,point],[0,point]]}
  }};
 });
 await page.goto('https://worker.test/');
 const nav=name=>page.getByRole('navigation').getByRole('button',{name,exact:true}).click();
 for(const name of ['Overview','Connection','Performance','System','Diagnostics','About']){
  await nav(name);
  const violations=await page.locator('.pane-header-tools button').evaluateAll(btns=>btns
   .filter(b=>!b.getAttribute('aria-label')||!b.title||b.textContent.trim()).length);
  assert.equal(violations,0,name+' header buttons');
 }
 await nav('Connection');await page.getByText('Linked to Kamaji',{exact:true}).waitFor();
 await nav('System');await page.getByText('Cloudflare',{exact:true}).waitFor();
 await page.getByText('Tailscale',{exact:true}).waitFor();
 assert.ok(await page.locator('.system-indicators').evaluate(el=>el.clientHeight>350),'System distributes its available height');
 await nav('Diagnostics');await page.getByText('Last verified check-in:',{exact:false}).waitFor();
 assert.ok(await page.locator('.diagnostics-grid').evaluate(el=>el.clientHeight>350),'Diagnostics stretches into the available pane');
 await nav('About');
 assert.ok(await page.locator('main>section').evaluate(el=>el.clientHeight<200),'Short About card is not stretched');
 assert.match(await page.locator('main').innerText(),/0\.2\.0-alpha\.12.*[0-9a-f]{10}/);
 await nav('Performance');
 const grid=page.locator('.performance-list');
 await grid.waitFor();
 assert.ok(await grid.evaluate(el=>el.scrollHeight>el.clientHeight && el.clientHeight>200),'Performance list scrolls internally');
 const first=grid.locator('tbody tr').first();
 assert.equal(await first.getByText('Not measured',{exact:true}).count(),3);
 assert.equal(await first.getByText('0',{exact:true}).count(),1);
 assert.equal(await page.locator('main').evaluate(el=>el.scrollHeight<=el.clientHeight+2),true,'Default performance pane itself does not scroll');
 assert.deepEqual(errors,[]);
 console.log('PASS pane layouts, accessible icon actions, provider states, build ID, and measured vs missing results');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
