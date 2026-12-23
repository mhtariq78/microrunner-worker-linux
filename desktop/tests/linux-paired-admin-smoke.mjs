import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://microrunner-admin.test',workerId='a'.repeat(32),now=1700000000;
const base={pairing:{worker_id:workerId,linked:true,status:'Verified'},control:{dispatch_reported:false,dispatch_enabled:false},capabilities:{},kamaji_checkin:{state:'checking',last_verified_epoch:now},authorization_until:now+3600,network:{known:false,profiles:[]},health:{local:'Fixture'}};
const initial={id:'image-reducer',label:'Image Reducer',eligible:true,agreed:true,enabled:true,can_change:true,reason:'Qualified',state:'Opted in',adjustable:false};
const lease={active:true,expires_at:now+3600,server_time:now,revision:4,max_months:12,unit:'months',amount:1,on_expiry:'notify_and_relink'};
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
try{
 for(const role of ['admin','viewer','native']){
  let revision=7,agreed=true,mutations=[],errors=[];
  const rows=()=>[{...initial,agreed,enabled:agreed}];
  const command=(c)=>{
    if(c.action==='capabilities')return {role,can_manage:role==='admin'};
    if(role==='viewer')throw new Error('Viewer denied');
    if(c.action==='agreements')return {state:'agreements_view',worker_id:workerId,relink:true,agreements:{revision,rows:rows()}};
    if(c.action==='agreement-save-set'){
      assert.deepEqual(c,{action:'agreement-save-set',worker:workerId,enable:[],disable:['image-reducer'],revision:7});
      mutations.push(c);agreed=false;revision++;
      return {state:'agreements_view',worker_id:workerId,relink:true,agreements:{revision,rows:rows()}};
    }
    if(c.action==='lease'){
      if(c.lease.action==='request'){
       assert.equal(c.lease.expected_revision,4);mutations.push(c);
       return {state:'lease_view',worker_id:workerId,relink:true,lease:{...lease,pending_request:{request_id:'x',amount:c.lease.amount,unit:c.lease.unit,expected_revision:4,requested_at:now,on_expiry:c.lease.on_expiry}}};
      }
      return {state:'lease_view',worker_id:workerId,relink:true,lease};
    }
    if(c.action==='relink'){assert.equal(c.email,'fixture@example.test');mutations.push(c);return {state:'pending_approval',worker_id:workerId,relink:true};}
    if(c.action==='check-relink'){mutations.push(c);return {state:'checking',worker_id:workerId,relink:true};}
    if(c.action==='status')return {state:'checking',worker_id:workerId,relink:true};
    throw Error('Unexpected command '+JSON.stringify(c));
  };
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.origin!==origin)return route.abort();
    if(u.pathname==='/api/v1/status')return route.fulfill({json:{...base,services:{known:true,revision,rows:rows()}}});
    if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:command(route.request().postDataJSON())});
    if(u.pathname==='/api/v1/runtime')return route.fulfill({json:{}});
    if(u.pathname==='/api/v1/system')return route.fulfill({json:{interfaces:[],lan_ipv4:[]}});
    if(u.pathname==='/api/v1/setup')return route.fulfill({json:{}});
    const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
    try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]||'application/octet-stream'})}catch{return route.abort()}
  });
  if(role==='native'){
    // Tauri invoke requests use a temporary same-origin test-only endpoint,
    // sharing the exact state fixture with the browser branch.
    await page.route(origin+'/mock-native',async route=>{
      const {name,args}=route.request().postDataJSON();
      let result;
      if(name==='kamaji_enrollment')result=command(args.command);
      else if(name==='worker_command')result={...base,services:{known:true,revision,rows:rows()}};
      else if(name==='worker_runtime_settings')result={};
      else if(name==='worker_system_settings')result={system:{interfaces:[],lan_ipv4:[]},setup:{},runtime:{}};
      else if(name==='worker_settings')result={doc:{profile:{worker_name:'Fixture',email:'fixture@example.test'},tunnels:[]}};
      else throw Error('Unexpected native fixture '+name);
      return route.fulfill({json:result});
    });
    await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())};});
  }
  await page.goto(origin+'/');
  const nav=page.getByRole('navigation',{name:'Worker sections'});
  await nav.getByRole('button',{name:'Agreements',exact:true}).click();
  const select=page.getByRole('checkbox',{name:'Select Image Reducer for hosting'});
  await select.waitFor();
  if(role==='viewer'){assert.equal(await select.isDisabled(),true);assert.equal(mutations.length,0)}
  else{
    await select.uncheck();assert.equal(mutations.length,0);
    await page.getByRole('button',{name:'Save agreement',exact:true}).click();
    assert.equal(mutations.length,0);
    await page.getByRole('button',{name:'Confirm save',exact:true}).click();
    await page.getByText('Hosting agreements confirmed by Kamaji.',{exact:true}).waitFor();
    assert.equal(mutations.length,1);assert.equal(await select.isChecked(),false);
    await nav.getByRole('button',{name:'Connection',exact:true}).click();
    const request=page.getByRole('button',{name:'Request approval',exact:true});await request.waitFor();await request.click();
    assert.equal(mutations.length,1);
    await page.getByRole('dialog').getByRole('button',{name:'Request approval',exact:true}).click();
    await page.getByText(/Pending admin approval:/).waitFor();
    assert.equal(mutations.length,2);
    if(role==='admin'){
      await page.getByRole('button',{name:'Reconnect existing Worker',exact:true}).click();
      await page.getByLabel('Registered operator email').fill('fixture@example.test');
      assert.equal(mutations.length,2);
      await page.getByRole('button',{name:'Reconnect',exact:true}).click();
      await page.getByText('Waiting for Kamaji Admin approval of this same Worker.',{exact:true}).waitFor();
      await page.getByRole('button',{name:'Check Kamaji approval',exact:true}).click();
      await page.getByText('Kamaji accepted this Worker check-in.',{exact:true}).waitFor();
      assert.equal(mutations.length,4);
    }
  }
  assert.deepEqual(errors,[]);await page.close();console.log(role.toUpperCase()+'_PAIRED_UI_PASS');
 }
}finally{await browser.close();}
