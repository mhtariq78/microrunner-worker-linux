import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import {chromium} from 'playwright';

const dir=resolve(process.argv[2]), workerFixture=JSON.parse(await readFile(new URL('../src/linux-preview-snapshot.json',import.meta.url),'utf8'));
const types={'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'};
const server=createServer(async(req,res)=>{
  const route=new URL(req.url,'http://127.0.0.1').pathname;
  const file=resolve(dir,route==='/'?'index.html':route.slice(1));
  if(!file.startsWith(dir+sep)) return res.writeHead(404).end();
  try {res.writeHead(200,{'Content-Type':types[extname(file)]??'application/octet-stream'}).end(await readFile(file));}
  catch{res.writeHead(404).end();}
});
await new Promise(ok=>server.listen(0,'127.0.0.1',ok));
let browser;
try {
  browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
  const url='http://127.0.0.1:'+server.address().port+'/';
  const page=await browser.newPage({viewport:{width:592,height:408}});
  const errors=[], outbound=[];
  page.on('pageerror',e=>errors.push(String(e)));
  page.on('request',req=>{if(!req.url().startsWith(url))outbound.push(req.url());});
  await page.addInitScript(({worker,runtime})=>{
    window.isTauri=true;
    const id='a'.repeat(27)+'97a65';
    let phase='registered', attempts=0;
    window.enrollmentActions=[];
    window.__TAURI_INTERNALS__={invoke:async(name,args)=>{
      if(name==='worker_command') return phase==='checking'?{...worker,pairing:{linked:false},
        control:{dispatch_enabled:false},kamaji_checkin:{state:'checking',last_verified_epoch:Math.floor(Date.now()/1000)}}:worker;
      if(name==='worker_runtime_settings') return runtime;
      if(name==='worker_settings') {
        if(args.command.action!=='snapshot')throw new Error('Connection must not write Settings');
        return {doc:{version:1,profile:{worker_name:'Preview',operator_name:'Operator',email:'operator@test.local',phone:'',city:'',country:'',site:'',address:''},tunnels:[]},path:null,autosave:false,last_saved:1838253600};
      }
      if(name==='kamaji_enrollment') {
        const cmd=args.command;
        window.enrollmentActions.push(cmd.action);
        if(cmd.action==='agreements') {
          if(phase!=='checking') throw new Error('Check-in required');
          return {state:'agreements_view',worker_id:id,relink:true,agreements:{revision:4,rows:[
            {id:'image-reducer',label:'Image Reducer',reason:'Podman runtime needs qualification',eligible:false,agreed:true,can_change:true},
            {id:'text-chat',label:'Text Chat',reason:'Not opted in',eligible:true,agreed:false,can_change:false},
          ]}};
        }
        if(cmd.action==='lease') {
          const c=cmd.lease;
          const before=window.testLease ?? {active:true,expires_at:1840932000,server_time:1838253600,revision:0,on_expiry:'notify_and_relink',max_months:36,unit:null,amount:null};
          const changed=c.action==='refresh'?{...before,revision:before.revision+1,unit:c.unit,amount:c.amount,
            on_expiry:c.on_expiry,expires_at:before.expires_at+86400}:c.action==='request'?
            {...before,pending_request:{request_id:'a'.repeat(32),unit:c.unit,amount:c.amount,on_expiry:c.on_expiry,requested_at:before.server_time,expected_revision:c.expected_revision}}:before;
          window.testLease=changed;
          return {state:'lease_view',worker_id:id,relink:true,lease:changed};
        }
        if(cmd.action==='request' && cmd.email==='operator@test.local') {
          if(cmd.profile.worker_name!=='Preview' || cmd.requested_lease?.unit!=='years' || cmd.requested_lease?.amount!==2)
            throw new Error('Missing signed-profile inputs for the local broker');
          phase='code_sent';
        }
        if(cmd.action==='verify' && cmd.code==='A'.repeat(26)) phase='pending_approval';
        if(cmd.action==='approval') {
          if(++attempts===1)return {state:'busy',worker_id:null,relink:false};
          phase='checking';
        }
        return {state:phase,worker_id:id,relink:true};
      }
      throw new Error('Fixture endpoint unavailable.');
    }};
  },workerFixture);
  await page.goto(url);
  const expected=['Overview','Connection','Agreements','Network','Tunnels','Jobs & history','Performance','System','Diagnostics','Runtime','Settings','About'];
  const nav=page.getByRole('navigation',{name:'Worker sections'});
  assert.deepEqual(await nav.getByRole('button').evaluateAll(nodes=>nodes.map(n=>n.getAttribute('aria-label'))),expected);
  for (const tab of expected) {
    await nav.getByRole('button',{name:tab,exact:true}).click();
    assert.equal(await nav.getByRole('button',{name:tab,exact:true}).getAttribute('aria-current'),'page');
    assert.ok(await page.locator('main').evaluate(el=>el.scrollWidth<=el.clientWidth+1),'Clipped pane: '+tab);
  }
  await nav.getByRole('button',{name:'Connection',exact:true}).click();
  await page.getByText('Preview',{exact:true}).waitFor();
  assert.equal(await page.getByLabel('Worker display name').count(),0);
  assert.equal(await page.getByLabel('Operator email').count(),0);
  await page.getByRole('button',{name:'Edit Worker Profile in Settings'}).click();
  await page.getByRole('heading',{name:'Worker profile'}).waitFor();
  assert.equal(await page.getByLabel('Worker display name').inputValue(),'Preview');
  await nav.getByRole('button',{name:'Connection',exact:true}).click();
  await page.getByText('Request an enrollment lease (optional)',{exact:true}).click();
  await page.getByLabel('Include a lease request').check();
  await page.getByLabel('Requested unit').selectOption('years');
  await page.getByLabel('Requested duration').fill('2');
  await page.getByRole('button',{name:'Reconnect'}).click();
  await page.getByRole('textbox',{name:'Verification code'}).fill('aaaa-aaaa-aaaa-aaaa-aaaa-aaaa-aa');
  await page.getByRole('button',{name:'Verify code'}).click();
  await page.getByText('Waiting for Kamaji Admin approval.',{exact:false}).waitFor();
  await page.getByText('The Worker is checking in. Try again shortly.',{exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Check Kamaji approval'}).count(),0);
  await page.getByRole('heading',{name:'Kamaji enrollment'}).locator('..').getByText('Checking in',{exact:true}).waitFor();
  assert.equal(await page.getByRole('button',{name:'Reconnect'}).count(),0);
  assert.deepEqual(await page.evaluate(()=>window.enrollmentActions.filter(x=>!['lease','status'].includes(x))),['request','verify','approval','approval']);
  assert.equal(await page.getByText('Worker ID',{exact:true}).count(),0);
  const lease=page.getByRole('region',{name:'Enrollment lease'});
  await lease.getByRole('button',{name:'Refresh lease'}).click();
  let dialog=page.getByRole('dialog',{name:'Refresh enrollment lease?'});
  await dialog.getByRole('button',{name:'Cancel'}).click();
  assert.equal(await page.evaluate(()=>window.testLease.revision),0);
  await lease.getByRole('button',{name:'Refresh lease'}).click();
  await dialog.getByRole('button',{name:'Refresh lease'}).click();
  await lease.getByText('Lease refreshed by Kamaji.').waitFor();
  const expiry=await lease.locator('.row').innerText();
  await lease.getByRole('button',{name:'Request approval'}).click();
  dialog=page.getByRole('dialog',{name:'Request admin approval?'});
  await dialog.getByRole('button',{name:'Request approval'}).click();
  await lease.getByText(/Pending admin approval/).waitFor();
  assert.equal(await lease.locator('.row').innerText(),expiry);
  assert.equal(await lease.getByRole('button',{name:'Request approval'}).isDisabled(),true);
  assert.deepEqual(errors,[]); assert.deepEqual(outbound,[]);
  await page.getByRole('button',{name:'Overview',exact:true}).click();
  const overview=page.locator('.overview-panel');
  await overview.getByText('a'.repeat(27)+'97a65',{exact:true}).waitFor();
  assert.match(await overview.locator('.row').filter({hasText:'Lease expiry'}).innerText(),/\d/);
  await overview.getByRole('heading',{name:'Job dispatch is off'}).waitFor();
  assert.equal(await overview.getByText('Not linked',{exact:true}).count(),0);
  assert.equal(await overview.locator('.metric-card').count(),3);
  await nav.getByRole('button',{name:'Agreements',exact:true}).click();
  const agreementList=page.getByRole('region',{name:'Service agreements'});
  await agreementList.getByText('Image Reducer',{exact:true}).waitFor();
  assert.ok(await agreementList.getByText('Podman runtime needs qualification',{exact:true}).count());
  assert.ok(await agreementList.getByLabel('Select Image Reducer').isChecked());
  // An already-agreed service remains withdrawable even if qualification
  // is currently held. An unauthorized new service stays disabled.
  const reducer=agreementList.getByLabel('Select Image Reducer');
  assert.equal(await reducer.isDisabled(),false);
  assert.equal(await agreementList.getByLabel('Select Text Chat').isDisabled(),true);
  await reducer.uncheck();
  assert.equal(await page.getByRole('button',{name:'Save agreement',exact:true}).isDisabled(),false);
  await page.getByRole('button',{name:'Discard edits',exact:true}).click();
  assert.ok(await reducer.isChecked());
  await page.getByRole('button',{name:'Refresh services',exact:true}).click();
  await page.getByText('Hosting agreements verified by Kamaji.',{exact:true}).waitFor();
  assert.deepEqual(errors,[]);
  // New Kamaji contract: same verified identity requests approval directly;
  // no verification-code UI or duplicate profile entry.
  const v2=await browser.newPage({viewport:{width:592,height:408}});
  await v2.addInitScript(({worker,runtime})=>{
    window.isTauri=true;
    const id='a'.repeat(27)+'97a65';let state='registered',actions=[];
    window.v2Actions=actions;
    window.__TAURI_INTERNALS__={invoke:async(name,args)=>{
      if(name==='worker_command')return state==='checking'?{...worker,pairing:{linked:false},kamaji_checkin:{state:'checking',last_verified_epoch:Math.floor(Date.now()/1000)}}:worker;
      if(name==='worker_runtime_settings')return runtime;
      if(name==='worker_settings')return {doc:{profile:{worker_name:'Current Worker',operator_name:'Operator',email:'operator@test.local'},tunnels:[]},autosave:false,path:null};
      if(name==='kamaji_enrollment'){
        const cmd=args.command;
        if(cmd.action==='lease')return {state:'lease_view',worker_id:id,relink:true,lease:{active:true,expires_at:1840932000,server_time:1838253600,revision:0,on_expiry:'relink',max_months:12,unit:'months',amount:6}};
        actions.push(cmd.action);
        if(cmd.action==='request'){if(cmd.profile?.worker_name!=='Current Worker')throw Error('Wrong saved profile');state='pending_approval';}
        if(cmd.action==='approval')state='checking';
        if(cmd.action==='verify')throw Error('Unexpected verification code');
        return {state,worker_id:id,relink:true};
      }
      throw Error('Fixture unavailable');
    }};
  },workerFixture);
  await v2.goto(url);
  await v2.getByRole('button',{name:'Connection',exact:true}).click();
  await v2.getByRole('button',{name:'Reconnect',exact:true}).click();
  await v2.getByText('Waiting for Kamaji Admin approval.',{exact:false}).waitFor();
  assert.equal(await v2.getByRole('textbox',{name:'Verification code'}).count(),0);
  await v2.getByRole('heading',{name:'Kamaji enrollment'}).locator('..').getByText('Checking in',{exact:true}).waitFor();
  assert.deepEqual(await v2.evaluate(()=>window.v2Actions.filter(x=>x!=='status')),['request','approval']);
  await v2.close();
  const lan=await browser.newPage();
  await lan.goto(url);
  await lan.getByRole('button',{name:'Connection',exact:true}).click();
  assert.equal(await lan.getByRole('heading',{name:'Kamaji enrollment'}).count(),0);
  assert.equal(await lan.getByRole('button',{name:'Reconnect'}).count(),0);
  assert.equal(await lan.getByRole('textbox',{name:'Verification code'}).count(),0);
  console.log('NATIVE_CONNECTION_UI=PASS: email, pasted code, Admin approval, accepted check-in; LAN controls absent');
} finally {
  await browser?.close();
  await new Promise(ok=>server.close(ok));
}
