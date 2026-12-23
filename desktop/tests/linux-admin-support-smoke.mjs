import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://microrunner-support.test',wid='a'.repeat(32),sid='f'.repeat(32),pin='c'.repeat(64);
const base={pairing:{worker_id:wid,linked:true},capabilities:{},control:{dispatch_reported:false},network:{profiles:[]}};
const matrix=Array.from({length:29},(_,y)=>Array.from({length:29},(_,x)=>x>=4&&x<25&&y>=4&&y<25&&(x+y)%3===0?'1':'0').join('')); // display fixture only, no credential
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
try{
 for(const [role,width,height] of [['native',750,550],['admin',1440,900],['viewer',1440,900]]){
  const errors=[],calls=[];let active=null;
  const page=await browser.newPage({viewport:{width,height}});page.on('pageerror',e=>errors.push(String(e)));
  const status=()=>({state:'ready',role:role==='native'?'local':role,address:'https://192.168.18.16:18799/',certificate_fingerprint:pin,certificate_expires:1900000000,devices:role==='viewer'?[{fingerprint:'a'.repeat(64),role:'viewer',state:'active',expires:1900000000}]:[{fingerprint:'a'.repeat(64),role:'admin',state:'active',expires:1900000000},{fingerprint:'b'.repeat(64),role:'viewer',state:'active',expires:1900000000}],legacy_count:role==='viewer'?null:2,can_pair:role==='native',invitation:role==='native'?active:null,ssh:{available:true,configured:true,running:false,devices:[]},public_certificate_pem:'-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----\n'});
  const command=c=>{
   if(c.action==='capabilities')return {role,can_manage:role==='admin'};
   if(c.action==='status')return {state:'registered',worker_id:wid};
   if(c.action==='admin-support'){
    if(c.mode==='status')return status();
    assert.equal(role,'native');calls.push(c);
    if(c.mode==='pair'){assert.equal(c.confirmed,true);active={session:sid,role:c.role,expires:Math.floor(Date.now()/1000)+300};return {state:'invitation',invitation:active,qr:matrix};}
    if(c.mode==='cancel'){assert.equal(c.session,sid);active=null;return {state:'cancelling',session:sid};}
   }
   return {};
  };
  await page.route('**/*',async route=>{
   const u=new URL(route.request().url());if(u.origin!==origin)return route.abort();
   if(u.pathname==='/api/v1/status')return route.fulfill({json:base});
   if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:command(route.request().postDataJSON())});
   if(u.pathname==='/mock-native'){const {name,args}=route.request().postDataJSON();return route.fulfill({json:name==='worker_command'?base:name==='worker_settings'?{doc:{profile:{},tunnels:[]}}:name==='worker_system_settings'?{system:{},setup:{},runtime:{}}:command(args.command)});}
   if(u.pathname.startsWith('/api/'))return route.fulfill({json:{}});
   const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
   try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]??'application/octet-stream'})}catch{return route.abort();}
  });
  if(role==='native')await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())}});
  await page.goto(origin+'/');const nav=page.getByRole('navigation',{name:'Worker sections'});await nav.getByRole('button',{name:'Network',exact:true}).click();
  await page.getByRole('button',{name:'Admin Support',exact:true}).click();
  const support=page.getByRole('region',{name:'Admin Support',exact:true});
  await support.getByText('https://192.168.18.16:18799/',{exact:true}).waitFor();
  assert.equal(await support.getByLabel('Certificate SHA-256 fingerprint').inputValue(),pin);
  assert.equal(await page.locator('main').evaluate(e=>e.scrollWidth>e.clientWidth+1),false);
  if(role==='native'){
   await support.getByRole('button',{name:'Pair Admin',exact:true}).click();
   let dialog=page.getByRole('dialog',{name:'Approve one paired Admin browser'});
   assert.equal(calls.length,0);await dialog.getByRole('button',{name:'Create one-time QR'}).click();
   dialog=page.getByRole('dialog',{name:'Private pairing invitation'});
   await dialog.getByRole('img',{name:'Private one-time pairing QR'}).waitFor();
   assert.deepEqual(calls[0],{action:'admin-support',mode:'pair',role:'admin',confirmed:true});assert.equal(await page.locator('dialog[open]').count(),1);
   await dialog.getByRole('button',{name:'Cancel invitation',exact:true}).click();
   await dialog.waitFor({state:'hidden'});assert(calls.some(x=>x.mode==='cancel'));assert.equal(active,null);
   await support.getByRole('button',{name:'Refresh',exact:true}).click();
   await support.getByRole('button',{name:'Pair SSH key',exact:true}).click();
   dialog=page.getByRole('dialog',{name:'Approve one dedicated SSH recovery'});
   await dialog.getByText(/administrative recovery shell/).waitFor();await dialog.getByRole('button',{name:'Cancel',exact:true}).click();
   assert(!calls.some(x=>x.role==='ssh'));
  }else{
   assert.equal(await support.getByRole('button',{name:'Pair Admin',exact:true}).count(),0);
   await support.getByText(/Pairing requires approval at the physical Worker console/).waitFor();
   assert.equal(calls.length,0);
  }
  const grid=support.getByRole('region',{name:'Trusted devices'});await grid.waitFor();
  assert.equal(await grid.locator('tbody tr').count(),role==='viewer'?1:2);
  assert.deepEqual(errors,[]);await page.close();console.log(role+' ADMIN_SUPPORT_PASS');
 }
}finally{await browser.close();}
