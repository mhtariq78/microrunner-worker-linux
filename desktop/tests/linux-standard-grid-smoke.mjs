import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://worker-standard.test',worker='a'.repeat(32);
const services=[{id:'synthetic-render',label:'Synthetic Render',eligible:true,agreed:true,can_change:true,reason:'Signed scope'}, {id:'image-reducer',label:'Image Reducer',eligible:true,agreed:false,can_change:true,reason:'Signed scope'},{id:'word-to-pdf',label:'Word to PDF',eligible:false,agreed:false,reason:'No qualification'},...Array.from({length:24},(_,i)=>({id:'service-'+i,label:'Service '+i,eligible:false,agreed:false,reason:'Not qualified'}))];
const profiles=[{id:'first',provider:'tailscale_funnel',description:'First profile',endpoint:'https://first.example.org'},{id:'second',provider:'tailscale_funnel',description:'Second profile',endpoint:'https://second.example.org'}];
const base={pairing:{worker_id:worker,linked:true},kamaji_checkin:{state:'checking',last_verified_epoch:1798041246},services:{known:true,rows:services.map(r=>({...r,enabled:r.agreed,adjustable:r.eligible}))},network:{profiles,known:true},control:{dispatch_reported:false},runs:[],health:{uptime_seconds:30,accepted_jobs:0,errors:0}};
const runtime={environment:'Linux native',qualification:'signed_release_verified',podman_detected:true,cgroup_v2:true,tiny_linux:{state:'Off',checks:[]}};
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
try{
 for(const [role,width,height] of [['native',750,550],['native',800,600],['admin',1440,900],['viewer',1440,900]]){
  let errors=[],writes=[];
  const page=await browser.newPage({viewport:{width,height}});
  const native=role==='native';
  const data={...base,capabilities:{tunnel_profiles:role!=='viewer'}};
  const cmd=(c={})=>{
   if(c.action==='capabilities')return {role,can_manage:role==='admin'};
   if(c.action==='status')return {state:'checking',worker_id:worker,relink:true};
   if(c.action==='agreements')return {state:'agreements_view',worker_id:worker,agreements:{revision:7,rows:services}};
   if(c.action==='lease')return {state:'lease_unavailable'};
   if(c.action==='virtualization')return {can_manage:true,can_enable:false,qualified:false,dispatch_enabled:false,checks:[],state:'Off'};
   writes.push(c);return {};
  };
  await page.route('**/*',async route=>{
   let u=new URL(route.request().url());if(u.origin!==origin)return route.abort();
   if(u.pathname==='/api/v1/status')return route.fulfill({json:data});
   if(u.pathname==='/api/v1/runtime')return route.fulfill({json:runtime});
   if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:cmd(route.request().postDataJSON())});
   if(u.pathname==='/mock-native'){let {name,args}=route.request().postDataJSON();let result=name==='worker_command'?data:name==='worker_runtime_settings'?runtime:name==='worker_settings'?{doc:{profile:{},tunnels:[]}}:name==='worker_system_settings'?{system:{scope:'host'},setup:{},runtime}:cmd(args?.command);return route.fulfill({json:result});}
   if(u.pathname.startsWith('/api/'))return route.fulfill({json:{}});
   const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
   try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]??'application/octet-stream'})}catch{return route.abort();}
  });
  page.on('pageerror',e=>errors.push(String(e)));
  if(native)await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())}});
  await page.goto(origin+'/');
  const nav=page.getByRole('navigation',{name:'Worker sections'});
  await nav.getByRole('button',{name:'Agreements',exact:true}).click();
  const grid=page.getByRole('region',{name:'Service agreements'});
  await grid.getByRole('checkbox',{name:'Select Image Reducer for hosting'}).waitFor();
  // One grid and a fixed footer. The text button must not borrow icon width.
  const g=await grid.boundingBox(),f=await page.locator('.grid-footer').boundingBox();
  assert(g.height>=180);assert(f.y+f.height<=height+1,JSON.stringify({role,width,height,g,f}));
  assert.equal(await page.locator('main').evaluate(e=>e.scrollWidth>e.clientWidth+1),false);
  const checkbox=grid.getByRole('checkbox',{name:'Select Image Reducer for hosting'});
  assert.equal(await checkbox.isDisabled(),role==='viewer');
  if(role!=='viewer'){
   const save=page.getByRole('button',{name:'Save agreement',exact:true});
   const cancel=page.getByRole('button',{name:'Discard edits',exact:true});
   assert((await save.boundingBox()).width>=64);assert((await cancel.boundingBox()).width>=64);
   await checkbox.check();assert.equal(await save.isDisabled(),false);await cancel.click();assert.equal(await checkbox.isChecked(),false);assert.equal(writes.length,0);
  }
  await page.getByRole('searchbox',{name:'Search service'}).fill('Word to PDF');
  assert.equal(await grid.locator('tbody tr').count(),1);
  await grid.getByRole('button',{name:'Details for Word to PDF'}).click();
  assert.equal(await page.locator('dialog[open]').count(),1);
  await page.getByRole('button',{name:'Close service details'}).click();
  await page.getByRole('button',{name:'Clear',exact:true}).click();assert.equal(await grid.locator('tbody tr').count(),27);
  await grid.getByRole('button',{name:/Service/}).first().click();
  assert.equal(await grid.locator('th[aria-sort]').getAttribute('aria-sort'),'descending');
  await nav.getByRole('button',{name:'Tunnels',exact:true}).click();
  const tunnelGrid=page.getByRole('region',{name:'Saved tunnel profiles'});
  await tunnelGrid.getByRole('button',{name:'Channels for First profile'}).waitFor();
  assert.equal(await page.locator('main .standard-grid').count(),1);
  await tunnelGrid.getByRole('button',{name:'Channels for First profile'}).click();
  let dlg=page.getByRole('dialog',{name:'Service channels'});await dlg.waitFor();
  assert.equal(await page.locator('dialog[open]').count(),1);
  if(role==='viewer')assert(await dlg.getByRole('button',{name:'Add channel'}).isDisabled());
  else {
   await dlg.getByRole('button',{name:'Add channel'}).click();
   dlg=page.getByRole('dialog',{name:'Add channel'});await dlg.waitFor();
   assert.equal(await page.locator('dialog[open]').count(),1);assert.equal(await dlg.locator('table').count(),0);
   await dlg.getByLabel('Channel name').fill('Voice channel');
   await dlg.getByLabel('Service ID').fill('voice-call');
   await dlg.getByLabel('Public HTTPS URL').fill('https://voice.example.org/voice/');
   await dlg.getByRole('button',{name:'Save',exact:true}).click();
   dlg=page.getByRole('dialog',{name:'Service channels'});await dlg.getByText('Voice channel',{exact:true}).waitFor();
   await dlg.getByRole('button',{name:'Edit channel Voice channel'}).click();
   await page.getByRole('dialog',{name:'Edit channel'}).getByRole('button',{name:'Cancel'}).click();
   assert.equal(await page.locator('dialog[open]').count(),1);
   await dlg.getByRole('button',{name:'Done'}).click();
   await tunnelGrid.getByRole('button',{name:'Channels for Second profile'}).click();
   await page.getByRole('dialog',{name:'Service channels'}).getByText('No channels on this connection yet.').waitFor();
  }
  await page.getByRole('dialog',{name:'Service channels'}).getByRole('button',{name:'Done'}).click();
  assert.equal(await page.locator('dialog[open]').count(),0);
  for(const tab of ['Overview','Connection','Network','Jobs & history','Performance','System','Diagnostics','Runtime','Settings','About']){
   await nav.getByRole('button',{name:tab,exact:true}).click();
   assert.equal(await page.locator('main').evaluate(e=>e.scrollWidth>e.clientWidth+1),false,tab+' horizontal overflow');
  }
  assert.deepEqual(errors,[]);console.log(JSON.stringify({role,width,height,agreementList:Math.round(g.height),footerY:Math.round(f.y),result:'PASS'}));await page.close();
 }
}finally{await browser.close()}
