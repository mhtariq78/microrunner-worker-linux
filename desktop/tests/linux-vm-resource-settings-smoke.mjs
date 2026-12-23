import {chromium} from 'playwright';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import assert from 'node:assert/strict';
const folder=resolve(process.argv[2]),origin='https://microrunner-vm-settings.test',id='a'.repeat(32);
const base={pairing:{worker_id:id,linked:true},capabilities:{},control:{dispatch_reported:false}};
const capacity={sampled_at:1798046000,threads:8,total_mib:12288,available_mib:8192,storage_gib:60,storage_path:'/var/lib/microrunner/virtualization',virtualization_exposed:true,kvm_accessible:true,graphics_acceleration:null,cpu_reserve_threads:1,memory_reserve_mib:512,disk_reserve_gib:2,cpu_budget_threads:7,memory_budget_mib:7680,disk_budget_gib:58,reservation_state:'not_implemented'};
let revision=0,allocation=null,writes=0,enabled=false;
const result=()=>({schema:1,revision,allocation,can_manage:true,can_edit:!enabled,capacity,within_measured_budget:!!allocation,qualified:false,dispatch_enabled:false,catalog:[{name:'Tiny Linux',state:'Image not yet reviewed',qualified:false,minimum_resources:null,can_test:false}]});
const browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
async function open(role){
 const errors=[];const page=await browser.newPage({viewport:role==='native'?{width:750,height:550}:{width:1440,height:900}});
 page.on('pageerror',e=>errors.push(String(e)));
 const cmd=c=>{
  if(c.action==='capabilities')return {role,can_manage:role==='admin'};
  if(c.action==='status')return {state:'registered',worker_id:id};
  if(c.action==='virtualization'){
   assert.notEqual(role,'viewer');
   if(c.mode==='settings_status')return result();
   if(c.mode==='settings_save'){
    if(enabled||c.expected_revision!==revision)return {state:'rejected'};
    assert.equal(c.allocation.graphics_3d,false);allocation=c.allocation;revision++;writes++;return result();
   }
   return {can_manage:true,can_enable:true,opted_in:enabled,qualified:false,dispatch_enabled:false,checks:[],state:'Off'};
  }
  return {};
 };
 await page.route('**/*',async route=>{
  const u=new URL(route.request().url());if(u.origin!==origin)return route.abort();
  if(u.pathname==='/api/v1/status')return route.fulfill({json:base});
  if(u.pathname==='/api/v1/runtime')return route.fulfill({json:{tiny_linux:{state:'Off',checks:[]}}});
  if(u.pathname==='/api/v1/admin/command')return route.fulfill({json:cmd(route.request().postDataJSON())});
  if(u.pathname==='/mock-native'){const {name,args}=route.request().postDataJSON();return route.fulfill({json:name==='worker_command'?base:name==='worker_settings'?{doc:{profile:{},tunnels:[]}}:cmd(args.command)});}
  if(u.pathname.startsWith('/api/'))return route.fulfill({json:{}});
  const f=resolve(folder,u.pathname==='/'?'index.html':u.pathname.slice(1));if(!f.startsWith(folder+sep))return route.abort();
  try{return route.fulfill({body:await readFile(f),contentType:{'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'}[extname(f)]??'application/octet-stream'})}catch{return route.abort();}
 });
 if(role==='native')await page.addInitScript(()=>{window.isTauri=true;window.__TAURI_INTERNALS__={invoke:(name,args)=>fetch('/mock-native',{method:'POST',body:JSON.stringify({name,args})}).then(r=>r.json())}});
 await page.goto(origin+'/');const nav=page.getByRole('navigation',{name:'Worker sections'});
 await nav.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('tab',{name:'Virtualization'}).click();
 return {page,nav,errors};
}
try{
 const {page:a,nav,errors:ae}=await open('admin');
 let form=a.getByRole('region',{name:'Virtualization settings'});
 await form.getByText('8 measured · 7 budget',{exact:false}).waitFor();
 assert(await form.getByLabel('3D acceleration',{exact:false}).isDisabled());
 assert(await form.getByRole('button',{name:'Save',exact:true}).isDisabled());
 await form.getByLabel('vCPU threads').fill('8');await form.getByLabel('Memory (MiB)').fill('512');await form.getByLabel('Disk (GiB)').fill('4');
 assert(await form.getByRole('button',{name:'Save',exact:true}).isDisabled());
 await form.getByLabel('vCPU threads').fill('2');await form.locator('#vm-kvm').check();
 assert(!await form.getByRole('button',{name:'Save',exact:true}).isDisabled());
 await nav.getByRole('button',{name:'Overview',exact:true}).click();
 await form.getByText('Save or cancel the VM resource edits before leaving.').waitFor();
 await form.getByRole('button',{name:'Save',exact:true}).click();await form.getByText('VM planning preferences saved. No guest or service started.').waitFor();
 assert.equal(writes,1);assert.equal(allocation.vcpu,2);assert.equal(allocation.use_kvm,true);
 const {page:n,errors:ne}=await open('native');
 const nf=n.getByRole('region',{name:'Virtualization settings'});
 await nf.getByLabel('vCPU threads').waitFor();assert.equal(await nf.getByLabel('vCPU threads').inputValue(),'2');
 assert.equal(await n.locator('main').evaluate(e=>e.scrollWidth>e.clientWidth+1),false);
 await nf.getByLabel('Memory (MiB)').fill('1024');revision++;
 await nf.getByRole('button',{name:'Save',exact:true}).click();await nf.getByText(/Save was not confirmed/).waitFor();
 assert.equal(allocation.ram_mib,512);await nf.getByRole('button',{name:'Cancel',exact:true}).click();assert.equal(await nf.getByLabel('Memory (MiB)').inputValue(),'512');
 enabled=true;await nf.getByRole('button',{name:'Refresh',exact:true}).click();await nf.getByLabel('Memory (MiB)').waitFor();assert(await nf.getByLabel('Memory (MiB)').isDisabled());
 const {page:v,errors:ve}=await open('viewer');await v.getByText(/Paired Admin access is required/).waitFor();assert.equal(await v.getByRole('button',{name:'Save',exact:true}).count(),0);
 assert.deepEqual([...ae,...ne,...ve],[]);assert.equal(writes,1);
 console.log('PASS: VM resource settings measured budgets, invalid bounds, native readback, stale save, runtime-on denial and viewer access');
}finally{await browser.close();}
