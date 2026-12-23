import assert from 'node:assert/strict';
import {createServer} from 'node:http';
import {readFile} from 'node:fs/promises';
import {resolve,extname,sep} from 'node:path';
import {chromium} from 'playwright';

const dir=resolve(process.argv[2]);
const fixture=JSON.parse(await readFile(new URL('../src/linux-preview-snapshot.json',import.meta.url),'utf8'));
const media={'.html':'text/html','.js':'text/javascript','.css':'text/css','.png':'image/png'};
const server=createServer(async(req,res)=>{
  const route=req.url==='/'?'index.html':req.url.slice(1);
  const file=resolve(dir,route);
  if(!file.startsWith(dir+sep)) return res.writeHead(404).end();
  try{const data=await readFile(file);res.writeHead(200,{'Content-Type':media[extname(file)]??'application/octet-stream'}).end(data);}catch{res.writeHead(404).end();}
});
await new Promise((ok)=>server.listen(0,'127.0.0.1',ok));
let browser;
try{
  browser=await chromium.launch({headless:true,...(process.argv[3]?{executablePath:process.argv[3]}:{})});
  const url='http://127.0.0.1:'+server.address().port+'/';
  const web=await browser.newPage({viewport:{width:800,height:600}});
  await web.goto(url);
  await web.locator('.worker-shell').waitFor();
  assert.equal(await web.getByRole('button',{name:'Close',exact:true}).count(),0);
  await web.getByRole('button',{name:'Settings',exact:true}).click();
  assert.equal(await web.getByRole('heading',{name:'Podman setup',exact:true}).count(),0);
  assert.equal(await web.getByRole('heading',{name:'HTTPS browser access',exact:true}).count(),0);
  await web.close();
  const desktop=await browser.newPage({viewport:{width:800,height:600}});
  await desktop.addInitScript(({worker,runtime})=>{
    window.isTauri=true;
    window.trace=[];window.enrollmentTrace=[];
    window.__TAURI_INTERNALS__={invoke:async(name,args)=>{
      window.trace.push(name); if(name==='kamaji_enrollment'){window.enrollmentTrace.push(args?.command);if(args?.command?.action==='status')return {state:'unavailable'};throw new Error('Unexpected enrollment mutation');}
      if(name==='worker_close_window') return;
      if(name==='worker_command') return worker;
      if(name==='worker_runtime_settings') return runtime;
      if(name==='worker_system_settings') return {
        system:{scope:'host'}, setup:{status:'detected_not_qualified'}, runtime:{podman_detected:true,cgroup_v2:true}
      };
      if(name==='https_admin_enrollment_status') return {schema:1,state:'unavailable'};
      throw new Error('Unavailable synthetic IPC');
    }};
  },fixture);
  await desktop.goto(url);
  const close=desktop.getByRole('button',{name:'Close',exact:true});
  await close.waitFor();
  assert.equal(await close.locator('svg').count(),1);
  assert.equal((await close.innerText()).trim(),'');
  await close.focus();
  await desktop.keyboard.press('Enter');
  const confirm=desktop.getByRole('dialog',{name:'Close the Worker UI?'});
  await confirm.waitFor();
  await confirm.getByText('mr-worker shell',{exact:true}).waitFor();
  assert.equal(await desktop.evaluate(()=>window.trace.includes('worker_close_window')),false);
  await confirm.getByRole('button',{name:'Cancel',exact:true}).click();
  assert.equal(await confirm.isVisible(),false);
  await close.click();
  await confirm.waitFor();
  await desktop.keyboard.press('Escape');
  assert.equal(await confirm.isVisible(),false);
  assert.equal(await desktop.evaluate(()=>window.trace.includes('worker_close_window')),false);
  await close.click();
  await confirm.getByRole('button',{name:'Close UI',exact:true}).click();
  await desktop.waitForFunction(()=>window.trace.filter(x=>x==='worker_close_window').length===1);
  assert.deepEqual(await desktop.evaluate(()=>window.trace.filter(x=>![
    'worker_command','worker_runtime_settings','worker_close_window','kamaji_enrollment'].includes(x))),[]);
  assert.equal(await desktop.evaluate(()=>window.enrollmentTrace.every(x=>x.action==='status'&&Object.keys(x).length===1)),true);
  await desktop.setViewportSize({width:592,height:408});
  const settings=desktop.getByRole('button',{name:'Settings',exact:true});
  await settings.focus();
  await desktop.keyboard.press('Enter');
  await desktop.getByRole('tab',{name:'System Settings',exact:true}).click();
  await desktop.getByRole('heading',{name:'Podman setup',exact:true}).waitFor();
  await desktop.getByText('Rootless Worker context',{exact:true}).waitFor();
  await desktop.getByText('Not checked',{exact:true}).first().waitFor();
  assert.equal(await desktop.getByRole('heading',{name:'HTTPS browser access',exact:true}).count(),0);
  await desktop.getByRole('button',{name:'Network',exact:true}).click();
  await desktop.getByText('Browser certificate enrollment is not enabled in this build.',{exact:false}).waitFor();
  assert.equal(await desktop.getByRole('button',{name:'Review request'}).count(),0);
  const edge=await close.boundingBox();
  assert.ok(edge.x+edge.width<=592 && edge.x+edge.width>=568);
  assert.equal(await desktop.locator('main').evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
  assert.equal(await close.isVisible(),true);
  console.log('Native-only close, fail-closed enrollment and read-only Podman setup passed at 592×408; HTTPS browser shows no setup controls.');
} finally {
  await browser?.close();
  await new Promise(ok=>server.close(ok));
}
