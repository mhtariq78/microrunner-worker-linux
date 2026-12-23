import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]);
const origin='https://microrunner-ui.test';
const workerId='a'.repeat(32), now=1700000000;
const rows=[{id:'image-reducer',label:'Image Reducer',eligible:true,agreed:true,enabled:true,can_change:true,reason:'Qualified',state:'Opted in',adjustable:false}];
const admission={observed:now,scopes:[{service:'image-reducer',variant:'still-image-to-png-v1',state:'eligible'}]};
const release={expires_at:now+3600,scopes:[{service:'image-reducer',variant:'still-image-to-png-v1',memory_mib:128,cpu_milli:1000,seconds:20}]};
const runtime={qualification:'signed_release_verified',podman_detected:true,cgroup_v2:true,environment:'Debian lab evidence',qualified_release:release,podman_admission:admission};
const base={pairing:{worker_id:workerId,linked:true,status:'Authenticated Worker status verified'},control:{dispatch_reported:false,dispatch_enabled:false},capabilities:{},
 kamaji_checkin:{state:'checking',last_verified_epoch:now},authorization_until:now+3600,services:{known:true,revision:1,rows,status:'Hosting agreements verified by Kamaji'},
 jobs:{known:true,history:'',status:'Kamaji verified ledger history',native_rows:[{job_id:'b'.repeat(32),service_id:'image-reducer',runtime:'linux-podman',queued_at:now-5,assigned_at:now-4,claimed_at:now-3,finished_at:now,outcome:'success',verified:true}]},
 network:{known:false,profiles:[],status:'Not reported'},health:{local:'Debian lab evidence'},qualification:{state:'signed_release_verified',release},podman_admission:admission};
const hostTelemetry=(n)=>({schema:1,boot_epoch:now-1000,uptime_ms:10000+n*5000,cpu_ticks:[100+n*30,200+n*100],memory_bytes:[536870912,1073741824],network_bytes:[['eth0',1000+n*500,2000+n*200]]});
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
try{
 for(const native of [true,false]){
   const page=await browser.newPage({viewport:{width:1440,height:900}});
   const errors=[];let polls=0;page.on('pageerror',e=>errors.push(String(e)));
   await page.route('**/*',async route=>{
    const u=new URL(route.request().url());
    if(u.origin!==origin)return route.abort();
    if(u.pathname==='/api/v1/status')return route.fulfill({json:{...base,host_telemetry:hostTelemetry(polls++)}});
    if(u.pathname==='/api/v1/runtime')return route.fulfill({json:runtime});
    if(u.pathname==='/api/v1/system')return route.fulfill({json:{scope:'host',interfaces:[],lan_ipv4:[]}});
    if(u.pathname==='/api/v1/setup')return route.fulfill({json:{}});
    const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));
    if(!f.startsWith(folder+sep))return route.abort();
    const type={'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]||'application/octet-stream';
    try{return await route.fulfill({body:await readFile(f),contentType:type})}catch{return route.abort()}
   });
   if(native)await page.addInitScript(({base,runtime,rows,workerId,now})=>{
     window.isTauri=true;let n=0;
     window.__TAURI_INTERNALS__={invoke:async(name,args)=>{
       if(name==='worker_command')return {...base,host_telemetry:{schema:1,boot_epoch:now-1000,uptime_ms:10000+(n++)*5000,cpu_ticks:[100+n*30,200+n*100],memory_bytes:[536870912,1073741824],network_bytes:[['eth0',1000+n*500,2000+n*200]]}};
       if(name==='worker_runtime_settings')return runtime;
       if(name==='worker_system_settings')return {system:{interfaces:[],lan_ipv4:[]},setup:{},runtime};
       if(name==='worker_settings')return {doc:{profile:{worker_name:'Fixture',operator_name:'Test',email:'fixture@example.test'},tunnels:[]}};
       if(name==='kamaji_enrollment') {
          if(args.command.action==='agreements')return {state:'agreements_view',worker_id:workerId,agreements:{revision:1,rows}};
          if(args.command.action==='lease')return {state:'lease_view',worker_id:workerId,lease:{active:true,expires_at:now+3600,server_time:now,revision:1,max_months:12,unit:'months',amount:1,on_expiry:'notify_and_relink'}};
          return {state:'checking',worker_id:workerId,relink:true};
       }
       throw Error('Unexpected fixture command');
     }};
   },{base,runtime,rows,workerId,now});
   await page.goto(origin+'/');
   const nav=page.getByRole('navigation',{name:'Worker sections'});
   assert.equal(await nav.getByRole('button').count(),12);
   await nav.getByRole('button',{name:'Jobs & history',exact:true}).click();
   await page.getByRole('cell',{name:'Verified success',exact:true}).waitFor();
   await page.getByText('image-reducer · linux-podman',{exact:true}).waitFor();
   const jobGrid=page.getByRole('region',{name:'Scrollable job history'});
   await jobGrid.getByRole('button',{name:'Details for job '+'b'.repeat(32)}).click();
   const job=page.getByRole('dialog',{name:'Job details'});
   await job.getByText('b'.repeat(32),{exact:true}).waitFor();
   await job.getByText('Verified by Kamaji',{exact:true}).waitFor();
   assert.equal(await page.locator('dialog[open]').count(),1);
   await job.getByRole('button',{name:'Done'}).click();
   await page.getByRole('searchbox',{name:'Filter jobs'}).fill('unmatched');
   await jobGrid.getByText('No reported jobs match this filter.').waitFor();
   await page.getByRole('button',{name:'Clear',exact:true}).click();
   await jobGrid.getByRole('button',{name:/Time/}).click();
   assert.equal(await jobGrid.locator('th[aria-sort]').getAttribute('aria-sort'),'ascending');
   await nav.getByRole('button',{name:'Performance',exact:true}).click();
   await page.getByText('Claim → finish / P95',{exact:true}).waitFor();
   await page.getByRole('button',{name:'Image Reducer',exact:true}).click();
   await page.getByText('Claim → finish',{exact:true}).waitFor();
   await page.getByRole('dialog').getByRole('button',{name:'Done',exact:true}).click();
   await nav.getByRole('button',{name:'Runtime',exact:true}).click();
   await page.getByText('Signed release verified',{exact:true}).waitFor();
   await page.getByText('Eligible for selection',{exact:true}).waitFor();
   await nav.getByRole('button',{name:'System',exact:true}).click();
   await page.getByRole('meter',{name:'Memory usage percent'}).waitFor();
   await page.getByRole('meter',{name:'CPU usage percent'}).waitFor({timeout:15000});
   await nav.getByRole('button',{name:'Agreements',exact:true}).click();
   await page.getByText('Image Reducer',{exact:true}).waitFor();
   assert.deepEqual(errors,[]);
   await page.close();
   console.log((native?'NATIVE':'LAN')+'_SHARED_EVIDENCE_UI=PASS');
 }
}finally{await browser.close();}
