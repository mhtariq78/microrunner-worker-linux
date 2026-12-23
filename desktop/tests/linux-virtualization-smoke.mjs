import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://microrunner-vm.test',id='a'.repeat(32);
const checks=(ready)=>['Intel VT-x or AMD-V exposed to Debian','KVM API accessible to dedicated process','4 CPU threads','8 GiB RAM with headroom','30 GiB dedicated storage'].map(label=>({label,passed:ready}));
const base={pairing:{worker_id:id,linked:true},kamaji_checkin:{state:'checking',last_verified_epoch:1700000000},capabilities:{},control:{dispatch_reported:false}};
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
try{
 for(const [role,ready] of [['admin',true],['native',true],['admin',false],['viewer',true]]){
  let on=false,calls=[],errors=[];
  const runtime=()=>({tiny_linux:{opted_in:on,state:on?'Preflight passed':'Off',checks:checks(ready),qualified:false,dispatch_enabled:false}});
  const control=(command)=>{
    if(command.action==='capabilities')return {role,can_manage:role==='admin'};
    if(command.action==='status')return {state:'registered',worker_id:id,relink:true};
    if(command.action==='lease')return {state:'lease_unavailable'};
    assert.equal(command.action,'virtualization');
    assert.notEqual(role,'viewer');
    if(command.mode!=='status'){
     assert.equal(ready,true);assert.equal(command.expected,on);calls.push(command.mode);on=command.mode==='enable';
    }
    return {...runtime().tiny_linux,can_manage:true,can_enable:ready,reason:'Dedicated runtime preflight; no VM or job started.'};
  };
  const page=await browser.newPage({viewport:{width:1440,height:900}});page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.origin!==origin)return route.abort();
    if(u.pathname==='/api/v1/status')return route.fulfill({json:base});
    if(u.pathname==='/api/v1/runtime')return route.fulfill({json:runtime()});
    if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:control(route.request().postDataJSON())});
    if(u.pathname==='/mock-native'){
      const {name,args}=route.request().postDataJSON();let answer;
      if(name==='worker_virtualization'||name==='kamaji_enrollment')answer=control(args.command);
      else if(name==='worker_command')answer=base;
      else if(name==='worker_runtime_settings')answer=runtime();
      else if(name==='worker_system_settings')answer={system:{},runtime:runtime(),setup:{}};
      else throw Error('Unexpected native command '+name);
      return route.fulfill({json:answer});
    }
    const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
    try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]??'application/octet-stream'})}catch{return route.abort()}
  });
  if(role==='native')await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())};});
  await page.goto(origin+'/');
  await page.getByRole('navigation',{name:'Worker sections'}).getByRole('button',{name:'Runtime',exact:true}).click();
  await page.getByText(/Intel VT-x or AMD-V exposed/).waitFor();
  const enable=page.getByRole('button',{name:'Enable VM runtime',exact:true});
  if(role==='viewer')assert.equal(await enable.count(),0);
  else{
   await enable.waitFor();await page.getByText('Dedicated runtime preflight; no VM or job started.').waitFor();
   if(ready){
    await enable.click();assert.deepEqual(calls,[]);
    await page.getByRole('button',{name:'Confirm',exact:true}).click();
    const disable=page.getByRole('button',{name:'Disable VM runtime',exact:true});
    await disable.waitFor();assert.deepEqual(calls,['enable']);
    await disable.click();await page.getByRole('button',{name:'Confirm',exact:true}).click();
    await page.getByRole('button',{name:'Enable VM runtime',exact:true}).waitFor();assert.deepEqual(calls,['enable','disable']);
   }else assert.equal(await enable.isDisabled(),true);
  }
  assert.deepEqual(errors,[]);await page.close();console.log(role.toUpperCase()+'_VM_READY_'+ready+'_PASS');
 }
}finally{await browser.close();}
