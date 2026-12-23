import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://worker-tunnel.test',worker='a'.repeat(32),id='b'.repeat(32);
const registry={revision:0,profiles:[]};let writes=0,readCalls=0;
const base={pairing:{worker_id:worker,linked:true},kamaji_checkin:{state:'checking',last_verified_epoch:1798041246},network:{profiles:[],known:true},control:{dispatch_reported:false},capabilities:{tunnel_profiles:false},runs:[]};
const current=(role)=>({schema:1,revision:registry.revision,can_manage_drafts:role!=='viewer',can_connect:false,profiles:structuredClone(registry.profiles)});
function drafts(command,role){
 if(command.action!=='tunnel-drafts')throw Error('wrong action');
 if(command.mode==='status'){readCalls++;return current(role);}
 if(role==='viewer')throw Error('viewer attempted write');
 if(command.expected_revision!==registry.revision)return {state:'rejected'};
 if(command.mode==='save'){
  const old=registry.profiles.find(r=>r.id===command.profile_id);
  const row={id,provider:command.provider,description:command.description,endpoint:command.endpoint,channels:old?.channels??[],credential_configured:!!command.provider_entry||old?.credential_configured===true,state:'Draft',route_verified:false};
  registry.profiles=old?[row]:[...registry.profiles,row];
 }else if(command.mode==='channels'){
  assert.equal(command.profile_id,id);registry.profiles[0].channels=command.channels;
 }else if(command.mode==='remove')registry.profiles=[];
 else throw Error('unexpected mode');
 writes++;registry.revision++;return current(role);
}
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
async function open(role){
 const page=await browser.newPage({viewport:{width:role==='native'?750:1440,height:role==='native'?550:900}});
 const errors=[];page.on('pageerror',e=>errors.push(String(e)));page.on('console',msg=>{if(msg.type()==='error'&&msg.text().includes('token-private-fixture'))errors.push('secret in console')});
 const cmd=c=>c.action==='capabilities'?{role,can_manage:role==='admin'}:c.action==='status'?{state:'checking',worker_id:worker}:c.action==='tunnel-drafts'?drafts(c,role):{};
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.origin!==origin)return route.abort();
  if(u.pathname==='/api/v1/status')return route.fulfill({json:base});
  if(u.pathname==='/api/v1/admin/tunnel-drafts')return route.fulfill({json:drafts(route.request().postDataJSON(),role)});
  if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:cmd(route.request().postDataJSON())});
  if(u.pathname==='/mock-native'){const {name,args}=route.request().postDataJSON();return route.fulfill({json:name==='worker_command'?base:name==='worker_settings'?{doc:{profile:{},tunnels:[]}}:cmd(args.command)});}
  if(u.pathname.startsWith('/api/'))return route.fulfill({json:{}});
  const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
  try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]??'application/octet-stream'})}catch{return route.abort();}
 });
 if(role==='native')await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())}});
 await page.goto(origin+'/');await page.getByRole('navigation',{name:'Worker sections'}).getByRole('button',{name:'Tunnels',exact:true}).click();
 await page.locator('select').filter({has:page.locator('option[value=cloudflare]')}).selectOption('cloudflare');
 return {page,errors};
}
try{
 const {page:admin,errors:ae}=await open('admin');
 await admin.getByRole('button',{name:'New profile',exact:true}).click();
 let dlg=admin.getByRole('dialog',{name:'New profile'});
 await dlg.getByLabel('Profile name').fill('Draft Worker');
 await dlg.getByLabel('Public HTTPS endpoint').fill('https://worker.example.com');
 await dlg.getByLabel('Tunnel token or setup command').fill('token-private-fixture');
 await dlg.getByRole('button',{name:'Save',exact:true}).click();
 const row=admin.getByRole('row',{name:'Draft Worker tunnel profile'});
 await row.getByText('Draft · Not connected',{exact:true}).waitFor();
 assert.equal(await row.getByRole('button',{name:'Connect',exact:true}).count(),0);
 assert.equal(writes,1);assert(!await admin.locator('body').innerText().then(s=>s.includes('token-private-fixture')));
 await row.getByRole('button',{name:'Channels for Draft Worker'}).click();
 await admin.getByRole('button',{name:'Add channel',exact:true}).click();
 dlg=admin.getByRole('dialog',{name:'Add channel'});
 await dlg.getByLabel('Channel name').fill('Voice');
 await dlg.getByLabel('Service ID').fill('voice-call');
 await dlg.getByLabel('Public HTTPS URL').fill('https://voice.example.com/voice/');
 await dlg.getByRole('button',{name:'Save',exact:true}).click();
 await admin.getByRole('dialog',{name:'Service channels'}).getByText('Voice',{exact:true}).waitFor();
 await admin.getByRole('button',{name:'Done',exact:true}).click();
 assert.equal(writes,2);assert.equal(registry.profiles[0].channels.length,1);
 const {page:native,errors:ne}=await open('native');
 let nrow=native.getByRole('row',{name:'Draft Worker tunnel profile'});
 await nrow.getByRole('button',{name:'Channels for Draft Worker'}).waitFor();
 assert.match(await nrow.getByRole('button',{name:'Channels for Draft Worker'}).innerText(),/1/);
 await nrow.getByRole('button',{name:'Edit',exact:true}).click();
 dlg=native.getByRole('dialog',{name:'Edit profile'});
 await dlg.getByLabel('Profile name').fill('Stale edit');
 registry.revision++; // Simulated other administration session.
 await dlg.getByRole('button',{name:'Save',exact:true}).click();
 await dlg.getByText('Draft change not confirmed. Refresh the list and review.').waitFor();
 assert.equal(registry.profiles[0].description,'Draft Worker');assert.equal(writes,2);
 await dlg.getByRole('button',{name:'Cancel'}).click();
 const {page:viewer,errors:ve}=await open('viewer');
 const vrow=viewer.getByRole('row',{name:'Draft Worker tunnel profile'});
 await vrow.waitFor();assert(await vrow.getByRole('button',{name:'Edit',exact:true}).isDisabled());
 assert(await vrow.getByRole('button',{name:'Remove',exact:true}).isDisabled());
 assert(await viewer.getByRole('button',{name:'New profile'}).isDisabled());
 await vrow.getByRole('button',{name:'Channels for Draft Worker'}).click();
 assert(await viewer.getByRole('button',{name:'Add channel'}).isDisabled());
 await viewer.getByRole('button',{name:'Done',exact:true}).click();
 await native.getByRole('button',{name:'Refresh tunnel profiles'}).click();
 await nrow.getByRole('button',{name:'Remove',exact:true}).click();
 dlg=native.getByRole('dialog',{name:'Remove local tunnel profile?'});
 await dlg.getByRole('button',{name:'Remove',exact:true}).click();
 await nrow.waitFor({state:'detached'});
 assert.equal(registry.profiles.length,0);assert.equal(writes,3);assert(readCalls>=4);
 assert.deepEqual([...ae,...ne,...ve],[]);
 console.log('PASS: shared protected draft UI create/channel/native reread/stale edit/viewer denial/remove; no connector or secret display');
}finally{await browser.close();}
