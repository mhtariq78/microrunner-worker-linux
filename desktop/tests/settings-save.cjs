const assert=require('node:assert/strict'),path=require('node:path');
const {chromium}=require('playwright');
const root=path.resolve(__dirname,'../dist');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.MR_BROWSER||'C:/Program Files/Google/Chrome/Application/chrome.exe'});
 try{
  const page=await browser.newPage({viewport:{width:750,height:550}});
  await page.route('https://worker.test/**',route=>{
   const url=new URL(route.request().url());
   return route.fulfill({path:path.join(root,url.pathname==='/'?'index.html':url.pathname.slice(1))});
  });
  await page.addInitScript(()=>{
   const copy=value=>JSON.parse(JSON.stringify(value));
   const profile={worker_name:'Original Worker',operator_name:'Owner',email:'operator@example.test'};
   window.settings={doc:{version:1,profile,tunnels:[]},path:null,autosave:false,last_saved:null,warning:null};
   window.calls=[];window.fileWrites=[];window.pickers=[];window.cancelSave=true;
   window.__TAURI_INTERNALS__={invoke:async(name,{command})=>{
    if(name==='worker_command')return {pairing:{linked:false},network:{profiles:[]},capabilities:{}};
    if(name!=='worker_settings')return {};
    const s=window.settings;
    window.calls.push(copy(command));
    if(command.action==='update'){
     s.doc=copy(command.doc);if(s.autosave)window.fileWrites.push(copy(s.doc));
    }else if(command.action==='save'){
     if(command.doc)s.doc=copy(command.doc);
     if(!s.path){
      window.pickers.push('save');
      if(window.cancelSave)return copy(s);
      s.path='G:/Fixture/Worker-settings.json';
     }
     s.last_saved=1840932000;window.fileWrites.push(copy(s.doc));
    }else if(command.action==='open'){
     window.pickers.push('open');
     s.path='G:/Fixture/Restored.json';
     s.doc.profile.worker_name='Restored Worker';
    }else if(command.action==='autosave'){
     s.autosave=command.enabled;
     if(s.autosave)window.fileWrites.push(copy(s.doc));
    }
    return copy(s);
   }};
  });
  await page.goto('https://worker.test/');
  await page.getByRole('button',{name:'Settings',exact:true}).click();
  const name=page.getByLabel('Worker display name');
  await name.waitFor();
  const save=page.getByRole('button',{name:'Save',exact:true});
  assert.equal(await save.count(),1);
  assert.equal(await page.getByRole('button',{name:/Save (as|profile)/i}).count(),0);
  await name.fill('Edited before cancel');
  await save.click();
  await page.waitForFunction(()=>window.pickers.length===1);
  assert.deepEqual(await page.evaluate(()=>[window.settings.doc.profile.worker_name,window.settings.path,window.fileWrites.length]),['Edited before cancel',null,0]);
  await page.evaluate(()=>window.cancelSave=false);
  await save.click();
  await page.getByText('G:/Fixture/Worker-settings.json',{exact:true}).waitFor();
  await name.fill('Explicit active save');
  await save.click();
  await page.waitForFunction(()=>window.fileWrites.length===2);
  assert.deepEqual(await page.evaluate(()=>[window.pickers.length,window.fileWrites[1].profile.worker_name,window.calls.at(-1).action]),[2,'Explicit active save','save']);
  await name.fill('Private autosave only');
  await page.waitForFunction(()=>window.settings.doc.profile.worker_name==='Private autosave only');
  assert.equal(await page.evaluate(()=>window.fileWrites.length),2);
  await page.getByLabel('Autosave to this file').check();
  await name.fill('Debounced file autosave');
  await page.waitForFunction(()=>window.fileWrites.some(d=>d.profile.worker_name==='Debounced file autosave'));
  await page.getByRole('button',{name:'Open file\u2026'}).click();
  await page.getByText('G:/Fixture/Restored.json',{exact:true}).waitFor();
  assert.equal(await name.inputValue(),'Restored Worker');
  assert.ok(!JSON.stringify(await page.evaluate(()=>window.calls)).includes('credential'));
  assert.ok(!JSON.stringify(await page.evaluate(()=>window.calls)).includes('token'));
  console.log('PASS: one Save; canceled new save flushes only locally; active Save never opens picker; autosave and Open still work');
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
