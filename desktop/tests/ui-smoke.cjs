const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const dist=path.resolve(__dirname,'../dist');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.MR_BROWSER || 'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
  for(const [width,height,deviceScaleFactor] of [[750,550,1],[750,550,1.25],[750,550,1.5],[750,550,2],[640,480,1],[390,700,1]]){
   const p=await browser.newPage({viewport:{width,height},deviceScaleFactor});
   const errors=[];p.on('pageerror',e=>errors.push(e.message));
   await p.route('https://worker.test/**',async route=>{
    const url=new URL(route.request().url());
    await route.fulfill({path:path.join(dist,url.pathname==='/'?'index.html':url.pathname.slice(1))});
   });
   await p.addInitScript(()=>{
    const profile={worker_name:'Studio worker',operator_name:'Operator',email:'operator@example.test'};
    const s={capabilities:{services:true,pairing:true,jobs:true,tunnel_status:true,embedded_tailscale:true,cloudflare_connector:true,tunnel_profiles:true},pairing:{linked:true,status:'Connected',worker_id:'worker-studio-01'},health:{last_heartbeat:'Just now',heartbeat_age_seconds:3,accepted_jobs:12,errors:0},network:{profiles:[{id:'p1',provider:'tailscale_funnel',description:'Studio connection',endpoint:'https://studio.example.ts.net'}],status:'Awaiting public route verification',tailscale:{running:true,profile_id:null}},jobs:{status:'Waiting for jobs',history:Array.from({length:18},(_,i)=>'Completed fixture-'+i+'\n  Job detail sequence '+i+' '+(i===0?'x'.repeat(900):'')).join('\n')},services:{known:true,status:'Ready to review',dirty:false,rows:Array.from({length:15},(_,i)=>({id:'service-'+i,label:'Service '+i,eligible:true,enabled:false,agreed:false,adjustable:true,state:'Available'}))},runs:[]};
    s.qualification={available:true,busy:false,status:'',report:{runtime:'standalone',runtime_readiness:'worker_reported_pass',
      started_at:1797354000,finished_at:1797354008,services:[{service:'image-reducer',variants:{'png-fixed':'verified'}},
        {service:'data-to-excel',variants:{'xlsx-fixed':'expired'}}]}};
    s.network.profiles.push({id:'cf1',provider:'cloudflare',description:'Synthetic Cloudflare',endpoint:'https://proof.example.com'});
    const storedChannels='microrunner:tunnel:channels:v1:cloudflare:cf1';
    localStorage.setItem(storedChannels,JSON.stringify(Array.from({length:6},(_,i)=>({name:'Fixture '+i,service:'fixture-'+i,url:'https://proof.example.com/channel/'+i}))));
    window.channelBefore=localStorage.getItem(storedChannels);
    window.testProviders=(cloudflare,tailscale)=>{
     s.network.cloudflare=cloudflare;s.network.tailscale=tailscale;
    };
    const profiles=s.network.profiles.slice();
    window.testSavedProfiles=show=>{s.network.profiles=show?profiles.slice():[];};
    window.connectCommands=[];
    window.commands=[];
    window.testRuntimeReady=true; let standaloneSelected=false; let runtimeHeld=false;
    window.agreementSaves=[];
    const testPaths={};
    window.addStorageFixture=()=>{
      Object.assign(s.services.rows[0],{id:'web-hosting-service-static',label:'Static Web Hosting',required_attributes:['storage_folder'],attribute_errors:[]});
      Object.assign(s.services.rows[1],{id:'hosted-tiny-linux',label:'Tiny Linux Hosting',required_attributes:['storage_folder'],attribute_errors:[]});
    };
    s.jobs.history='2027-01-15T08:00:03Z  Data to Excel (customer / Standalone)  Not acknowledged\n  Job 0123456789abcdef0123456789abcdef\n'+s.jobs.history;
    s.services.rows[14].id='synthetic-image-resize';
    s.services.rows[13].id='word-to-pdf';
    s.services.rows[13].eligible=false;
    s.services.rows[13].adjustable=false;
    s.services.rows[13].kamaji_hold='Waiting for a separately qualified renderer.';
    s.services.rows[13].runtime_lanes={standalone:false,windows_process:false,windows_hyperv:false,podman:false};
    window.__TAURI_INTERNALS__={invoke:async(name,{command:c})=>{
     window.commands.push(c.action);
     if(c.action==='refresh_job_history')s.jobs.history=s.jobs.history.replace('Not acknowledged','Completed / Kamaji acknowledged');
     if(c.action==='retest_static_service'){window.staticRetestCommand=c;s.services.status=window.staticLocalRecorded?'Local Static Hosting retest passed and Kamaji recorded it. Refresh services to review eligibility. Public routing and agreements were not changed.':'Kamaji could not start the Static Hosting retest (static_retest_not_configured).';}
     if(c.action==='qualify_runtime'){window.qualificationCommand=c;s.qualification.status='Checking Standalone readiness before testing services.';}
     if(c.action==='start_cloudflare_connector')window.connectCommands.push(c);
     if(c.action==='refresh')s.network.tailscale={profile_id:'p1',running:false,retrying:true};
     if(name==='worker_settings'){
      if(c.action==='pick_service_path')testPaths[c.service]='G:/Fixture/'+c.service;
      return {doc:{version:1,profile,tunnels:[]},autosave:false,service_paths:{...testPaths}};
     }
     if(name==='worker_enrollment_lease'){
      const old=window.testLease||{active:true,expires_at:1840932000,server_time:1838253600,revision:0,on_expiry:'notify_and_relink',max_months:36};
      if(c.action==='status') return old;
      if(c.expected_revision!==old.revision)throw Error('Stale or invalid lease request');
      if(c.action==='request'){
       (window.testLeaseApprovalCalls ||= []).push(c);
       window.testLease={...old,pending_request:{request_id:'r1',unit:c.unit,amount:c.amount,on_expiry:c.on_expiry,expected_revision:c.expected_revision,requested_at:old.server_time}};
       return window.testLease;
      }
      if(c.action!=='refresh')throw Error('Stale or invalid lease request');
      window.testLease={...old,expires_at:old.expires_at+31536000,revision:1,unit:c.unit,amount:c.amount,on_expiry:c.on_expiry};
      window.testLeaseRequest=c;
      return window.testLease;
     }
     if(name==='worker_runtime_settings'){
      if(c.action==='save'){
       if(!window.testRuntimeReady||c.requested.windows_containers||c.requested.podman)throw new Error('No verified runtime');
       standaloneSelected=c.requested.standalone;
      }else if(c.action==='check_windows_prerequisites'){
       window.testWindowsPrerequisites={host_compute:'access_denied',portable_bundle:'matching',fixture:'not_approved'};
      }else if(c.action!=='snapshot')throw new Error('Unknown runtime action');
      return {choices:{windows_containers:false,podman:false,standalone:standaloneSelected},
        capability:{windows_containers:'unknown',podman:'unknown',standalone:window.testRuntimeReady?'ready':'unknown'},
        inventory:{windows_host_compute:'present',wsl_launcher:'present'},windows_process:window.testWindowsPrerequisites??null};
     }
     if(c.action==='stage_service'){s.services.dirty=true;s.services.rows.find(x=>x.id===c.id).enabled=c.enabled;if(c.id==='synthetic-image-resize'&&c.enabled)runtimeHeld=false;}
     if(c.action==='discard_service_edits'){s.services.dirty=false;for(const x of s.services.rows)x.enabled=x.agreed&&(x.id!=='synthetic-image-resize'||!runtimeHeld&&standaloneSelected&&window.testRuntimeReady);}
     if(c.action==='save_service_agreement'){
      for(const x of s.services.rows)x.attribute_errors=x.enabled&&x.required_attributes?.includes('storage_folder')&&!testPaths[x.id]?['Choose and apply a local storage folder in Service attributes.']:[];
      if(s.services.rows.some(x=>x.attribute_errors.length)){
       s.services.status='Agreement not sent. Fix the highlighted service attributes and save again.';
      }else{
       window.agreementSaves.push(s.services.rows.filter(x=>x.enabled).map(x=>x.id));
       s.services.dirty=false;
       for(const x of s.services.rows)x.agreed=x.enabled;
      }
     }
     const fixture=s.services.rows[14];
     fixture.eligible=standaloneSelected&&window.testRuntimeReady;
     if(!fixture.eligible){if(fixture.agreed)runtimeHeld=true;fixture.enabled=false;}
     if(runtimeHeld)fixture.enabled=false;
     fixture.adjustable=fixture.eligible;
     fixture.state=!fixture.enabled&&fixture.agreed?'Pending opt-out':fixture.eligible?'Available':'Not eligible';
     s.services.dirty=s.services.rows.some(x=>x.agreed!==x.enabled);
     fixture.reason=fixture.eligible?'Kamaji eligibility check passed.':'Choose a compatible, verified runtime in Runtime.';
     return structuredClone(s);
    }};
   });
   if(width===750 && deviceScaleFactor===1){
    const registration=await browser.newPage({viewport:{width,height}});
    await registration.route('https://worker.test/**',async route=>{
     const url=new URL(route.request().url());
     await route.fulfill({path:path.join(dist,url.pathname==='/'?'index.html':url.pathname.slice(1))});
    });
    await registration.addInitScript(()=>{
     window.enrollCommands=[];
     const profile={worker_name:'Fixture device',operator_name:'Fixture person',email:'fixture@example.test'};
     window.__TAURI_INTERNALS__={invoke:async(name,{command})=>{
      if(name==='worker_settings')return {doc:{version:1,profile,tunnels:[]}};
      if(command.action==='request_pairing_email')window.enrollCommands.push(command);
      return {capabilities:{pairing:true},pairing:{linked:false,status:'Not linked'},services:{rows:[]}};
     }};
    });
    await registration.goto('https://worker.test/');
    await registration.getByRole('navigation').getByRole('button',{name:'Connection',exact:true}).click();
    await registration.getByRole('button',{name:'Send verification code'}).click();
    await registration.getByRole('button',{name:'Back to contact details'}).click();
    assert.equal(await registration.evaluate(()=>Object.hasOwn(window.enrollCommands[0],'requested_lease')),false);
    await registration.getByText('Request an enrollment lease (optional)').click();
    await registration.getByLabel('Include a lease request').check();
    await registration.getByLabel('Requested unit').selectOption('years');
    await registration.getByLabel('Requested duration').fill('2');
    await registration.getByRole('button',{name:'Send verification code'}).click();
    await registration.getByRole('button',{name:'Verify code'}).waitFor();
    assert.deepEqual(await registration.evaluate(()=>window.enrollCommands[1].requested_lease),{unit:'years',amount:2,on_expiry:'notify_and_relink'});
    assert.equal(await registration.getByText('Lease refreshed by Kamaji.').count(),0);
    await registration.close();
   }
   await p.goto('https://worker.test/');
   await p.locator('.pane-title').getByText('Your worker, at a glance.').waitFor();
   await p.waitForFunction(()=>document.querySelector('.sync-state').textContent.includes('Updated'));
   const tunnelCount=p.locator('.metric-card').filter({hasText:'TUNNEL CONNECTIONS'}).locator('strong');
   assert.equal((await tunnelCount.innerText()).trim(),'1 active','running node before profile binding');
   await p.getByRole('button',{name:'Refresh worker'}).click();
   await p.waitForFunction(()=>document.querySelectorAll('.metric-card strong')[2].textContent.trim()==='0 active');
   if(width===750 && !process.env.MR_NO_SCREENSHOT)await p.screenshot({path:path.resolve(__dirname,'../overview-preview.png'),fullPage:true});
   for(const name of ['Overview','Connection','Agreements','Network','Jobs & history','Performance','System','Diagnostics','Runtime','Settings','About']){
    await p.getByRole('navigation').getByRole('button',{name,exact:true}).click();
    await p.waitForTimeout(60);
    const headers=await p.evaluate(()=>{
     const header=document.querySelector('.workspace-header');
     const paneTitle=header.querySelector('h1');
     const tagline=header.querySelector('.pane-title p');
     return {one:document.querySelectorAll('h1').length===1,title:paneTitle.textContent,tagline:tagline.textContent,ink:getComputedStyle(paneTitle).color,ordered:tagline.getBoundingClientRect().top>=paneTitle.getBoundingClientRect().bottom,fit:header.scrollWidth<=header.clientWidth+1,labelled:document.querySelector('main').getAttribute('aria-labelledby')===paneTitle.id};
    });
    const titles={'Overview':'Overview','Connection':'Connect to Kamaji','Agreements':'Service hosting agreements','Network':'Network','Jobs & history':'Jobs & history','Performance':'Service performance','System':'System indicators','Diagnostics':'Health & diagnostics','Runtime':'Service runtime','Settings':'Worker settings','About':'About'};
    assert.ok(headers.one&&headers.ordered&&headers.fit&&headers.labelled&&headers.tagline.length>0,`Headings and supporting line for ${name}`);
    assert.equal(headers.title,titles[name]);
    assert.equal(headers.ink,'rgb(52, 55, 61)');
    const layout=await p.evaluate(()=>{const m=document.querySelector('main');return {documentFits:document.documentElement.scrollWidth<=innerWidth,mainFits:m.scrollWidth<=m.clientWidth+2,scrolls:getComputedStyle(m).overflowY==='auto',card:getComputedStyle(m.querySelector(':scope > section')).borderTopWidth==='1px'};});
    assert.ok(layout.documentFits,`${name} document overflow at ${width}`);
    assert.ok(layout.mainFits,`${name} main overflow at ${width}`);
    if (width === 750) {
     const reachability = await p.evaluate(() => {
      const pane = document.querySelector('main');
      const header = document.querySelector('.workspace-header');
      const nav = document.querySelector('nav');
      const initial = [header.offsetTop, nav.getBoundingClientRect().top];
      for (const el of pane.querySelectorAll('button, summary, input, select')) {
       if (!el.getClientRects().length || el.closest('details:not([open])') && el.tagName !== 'SUMMARY') continue;
       el.scrollIntoView({block:'nearest'});
       const rect = el.getBoundingClientRect(), bounds = pane.getBoundingClientRect();
       if (rect.left < bounds.left || rect.right > bounds.right + 1 ||
           rect.top < bounds.top - 1 || rect.bottom > bounds.bottom + 1) return el.outerHTML;
      }
      return header.offsetTop === initial[0] && nav.getBoundingClientRect().top === initial[1] ? '' : 'Header or navigation moved';
     });
     assert.equal(reachability, '', name + ' unreachable control');
    }
    assert.ok(layout.card,`${name} missing outer card`);
    if(name==='Jobs & history'){
     assert.ok(await p.locator('.job-log-grid').evaluate(el=>getComputedStyle(el).overflowY==='auto'&&getComputedStyle(el.querySelector('th')).position==='sticky'));
     assert.equal(layout.scrolls,false,'Only the job grid should scroll');
    }else assert.ok(layout.scrolls,`${name} cannot scroll`);
   }
   await p.getByRole('navigation').getByRole('button',{name:'Overview',exact:true}).click();
   const expiry=p.locator('.row').filter({hasText:'Lease expiry'});
   await expiry.waitFor();
   assert.ok(!(await expiry.innerText()).includes('Not verified'),'verified expiry in Worker identity');
   await p.getByRole('navigation').getByRole('button',{name:'Settings',exact:true}).click();
   await p.getByRole('heading',{name:'Settings file',exact:true}).waitFor();
   assert.equal(await p.getByRole('region',{name:'Enrollment lease'}).count(),0);
   await p.getByRole('navigation').getByRole('button',{name:'Connection',exact:true}).click();
   const lease=p.getByRole('region',{name:'Enrollment lease'});
   await lease.getByRole('button',{name:'Refresh lease'}).waitFor();
   await lease.getByLabel('Unit').selectOption('years');
   await lease.getByLabel('Duration').fill('2');
   await lease.getByLabel('On expiry').selectOption('relink');
   await lease.getByRole('button',{name:'Refresh lease'}).click();
   const leaseConfirmation=p.getByRole('dialog',{name:'Refresh enrollment lease?'});
   await leaseConfirmation.getByRole('button',{name:'Cancel'}).click();
   assert.equal(await p.evaluate(()=>window.testLeaseRequest),undefined);
   await lease.getByRole('button',{name:'Refresh lease'}).click();
   await leaseConfirmation.getByRole('button',{name:'Refresh lease'}).click();
   await lease.getByText('Lease refreshed by Kamaji.').waitFor();
   assert.deepEqual(await p.evaluate(()=>window.testLeaseRequest),{action:'refresh',unit:'years',amount:2,on_expiry:'relink',expected_revision:0});
   const expiryBefore=(await lease.locator('.row').innerText());
   const approvalButton=lease.getByRole('button',{name:'Request approval'});
   await approvalButton.click();
   const approvalDialog=p.getByRole('dialog',{name:'Request admin approval?'});
   await approvalDialog.getByRole('button',{name:'Cancel'}).click();
   assert.equal(await p.evaluate(()=>window.testLeaseApprovalCalls),undefined,'Cancel must not submit');
   await approvalButton.click();
   await approvalDialog.getByRole('button',{name:'Request approval'}).click();
   await lease.getByText(/Pending admin approval/).waitFor();
   assert.deepEqual(await p.evaluate(()=>window.testLeaseApprovalCalls),[{action:'request',unit:'years',amount:2,on_expiry:'relink',expected_revision:1}]);
   assert.equal(await lease.locator('.row').innerText(),expiryBefore);
   assert.ok(await approvalButton.isDisabled(),'Cannot re-submit while pending');
   assert.equal(await lease.getByText('Lease refreshed by Kamaji.').count(),0);
   await lease.getByRole('button',{name:'Check lease'}).click();
   await lease.getByText(/Pending admin approval/).waitFor();
   assert.equal(await p.evaluate(()=>window.testLeaseApprovalCalls.length),1);
   const layout=await lease.locator('.lease-fields').evaluate(el=>{
    const [duration,unit,expiry,actions]=Array.from(el.children,x=>x.getBoundingClientRect());
    return {oneRow:Math.abs(duration.bottom-unit.bottom)<=2&&Math.abs(duration.bottom-expiry.bottom)<=2&&Math.abs(duration.bottom-actions.bottom)<=2,fit:el.scrollWidth<=el.clientWidth+2};
   });
   if(width===750)assert.ok(layout.oneRow,'Lease controls are a single row at the Worker window size');
   assert.ok(layout.fit,'Compact lease controls do not overflow');
   await p.getByRole('navigation').getByRole('button',{name:'Runtime',exact:true}).click();
   const runtime=p.getByRole('region',{name:'Service runtime'});
   await p.locator('.workspace-header').getByRole('button',{name:'Refresh runtime status'}).click();
   await runtime.getByRole('button',{name:'Take/Retake Qualification Test',exact:true}).click();
   assert.deepEqual(await p.evaluate(()=>window.qualificationCommand),{action:'qualify_runtime',runtime:'standalone'});
   await runtime.getByText('Last test:',{exact:false}).waitFor();
   assert.notEqual(await runtime.locator('p').filter({hasText:'Last test:'}).locator('strong').innerText(),'No completed test recorded');
   await runtime.getByText('View qualification report',{exact:true}).click();
   await runtime.getByText('Runtime check: Standalone passed on this Worker.').waitFor();
   await runtime.getByText('png fixed: Passed: output verified by Kamaji').waitFor();
   await runtime.getByText('xlsx fixed: Not qualified: no verified result before the deadline').waitFor();
   await runtime.getByText('View qualification report',{exact:true}).click();
   await runtime.getByText('Windows Host Compute components detected (inventory only).').waitFor();
   await runtime.getByText('WSL launcher detected (inventory only).').waitFor();
   await runtime.getByText('Detection alone does not qualify this device to run services.',{exact:false}).waitFor();
   assert.equal(await runtime.getByText('Readiness not verified',{exact:true}).count(),2);
   const runtimeTheme=await runtime.evaluate(el=>{
    const mode=el.querySelector('.runtime-mode'), label=mode.querySelector('label'), shell=el.closest('main');
    return {family:getComputedStyle(label).fontFamily===getComputedStyle(shell).fontFamily,size:getComputedStyle(label).fontSize,fit:mode.scrollWidth<=mode.clientWidth+1};
   });
   assert.ok(runtimeTheme.family&&runtimeTheme.fit&&runtimeTheme.size==='12px');
   assert.equal(await runtime.locator('.runtime-mode-heading label').first().evaluate(e=>getComputedStyle(e).color),'rgb(52, 55, 61)');
   for(const name of ['Windows Containers','Podman (Linux)']){
    const toggle=runtime.getByRole('checkbox',{name,exact:true});
    assert.ok(await toggle.isDisabled(), name+' must stay disabled without readiness');
    assert.equal(await toggle.isChecked(),false);
   }
   await runtime.getByRole('button',{name:'Check Windows prerequisites'}).click();
   const windowsPrerequisites=runtime.getByRole('list',{name:'Windows process-isolation prerequisites'});
   await windowsPrerequisites.getByText(/cannot read/).waitFor();
   await windowsPrerequisites.getByText(/match the reviewed executable hashes/).waitFor();
   await windowsPrerequisites.getByText(/Staged image files do not prove readiness/).waitFor();
   assert.ok(await runtime.getByRole('checkbox',{name:'Windows Containers',exact:true}).isDisabled(),'No evidence from matching bits alone');
   const nativeMode=runtime.getByRole('checkbox',{name:'Standalone (no container)',exact:true});
   assert.ok(await nativeMode.isEnabled());
   assert.equal(await nativeMode.isChecked(),false,'Offline evidence never opts in automatically');
   await runtime.getByText('Offline check passed for the bundled private fixtures only.').waitFor();
   await nativeMode.check();
   await p.getByRole('navigation').getByRole('button',{name:'Agreements',exact:true}).click();
   const fixtureAgreement=p.getByRole('checkbox',{name:'Select Service 14 for hosting',exact:true});
   assert.ok(await fixtureAgreement.isEnabled());
   assert.equal(await fixtureAgreement.isChecked(),false,'Selecting a runtime does not opt the service in');
   if(width===750&&deviceScaleFactor===1) {
    const local=p.locator('.private-test-preferences');
    await local.getByText('Local private test preferences',{exact:true}).click();
    const rgb=local.getByRole('checkbox',{name:'Private RGB resize',exact:true});
    const csv=local.getByRole('checkbox',{name:'Private CSV summary',exact:true});
    assert.equal(await local.getByRole('checkbox').count(),5);
    assert.ok(!(await rgb.isChecked())&&!(await csv.isChecked()));
    const priorWrites=await p.evaluate(()=>window.agreementSaves.length);
    await rgb.check(); await csv.check();
    await p.getByRole('navigation').getByRole('button',{name:'Overview',exact:true}).click();
    await p.getByRole('navigation').getByRole('button',{name:'Agreements',exact:true}).click();
    await local.getByText('Local private test preferences',{exact:true}).click();
    assert.ok(await rgb.isChecked()&&await csv.isChecked());
    await csv.uncheck(); await rgb.uncheck();
    assert.equal(await p.evaluate(()=>window.agreementSaves.length),priorWrites);
    await local.getByText('Local private test preferences',{exact:true}).click();
   }
   const agreementRegion=p.getByRole('region',{name:'Service agreements'});
   if(width===750&&deviceScaleFactor===1){
    const unavailable=agreementRegion.getByRole('row').filter({has:p.getByRole('checkbox',{name:'Select Service 13 for hosting',exact:true})});
    const commandsBefore=await p.evaluate(()=>window.agreementSaves.length);
    await unavailable.getByText('Why unavailable?',{exact:true}).click();
    const reasons=unavailable.locator('.service-lane-details');
    await reasons.getByText('Waiting for a separately qualified renderer.',{exact:false}).waitFor();
    for(const lane of ['Standalone','Windows Containers','Podman'])await reasons.locator('dt').getByText(lane,{exact:true}).waitFor();
    assert.equal(await reasons.getByText(/No verified service variant is mapped/).count(),3);
    assert.equal(await unavailable.getByRole('checkbox').isDisabled(),true);
    assert.equal(await p.evaluate(()=>window.agreementSaves.length),commandsBefore);
    await unavailable.getByText('Why unavailable?',{exact:true}).click();
   }
   const agreementActions=p.getByRole('group',{name:'Agreement actions'});
   const refreshAgreement=agreementActions.getByRole('button',{name:'Refresh services',exact:true});
   const saveAgreement=agreementActions.getByRole('button',{name:'Save agreement',exact:true});
   const undoAgreement=agreementActions.getByRole('button',{name:'Discard edits',exact:true});
   assert.ok(await saveAgreement.isDisabled()&&await undoAgreement.isDisabled(),'Clean agreement cannot be saved or undone');
   const withTitle=await agreementActions.getByRole('button').evaluateAll(buttons=>buttons.every(b=>b.title===b.getAttribute('aria-label')&&b.querySelector('svg')));
   assert.equal(withTitle,true);
   const agreeLayout=await agreementRegion.evaluate(el=>{
    const {clientWidth,clientHeight,scrollWidth,scrollHeight}=el;
    const grid=el.closest('.agreement-grid'), heading=document.querySelector('.workspace-header .agreement-actions');
    return {fit:scrollWidth<=clientWidth+1,scroll:scrollHeight>clientHeight&&getComputedStyle(el).overflowY==='auto',ordered:heading.compareDocumentPosition(grid)&Node.DOCUMENT_POSITION_FOLLOWING};
   });
   assert.ok(agreeLayout.fit&&agreeLayout.scroll&&agreeLayout.ordered);
   const tall=await agreementRegion.evaluate(el=>el.clientHeight);
   assert.ok(tall>=Math.min(280,height-210),'Agreement grid uses remaining workspace');
   assert.equal(await agreementRegion.locator('thead th').first().evaluate(el=>getComputedStyle(el).position),'sticky');
   await p.getByLabel('Search service').fill('Service 14');
   assert.equal(await agreementRegion.getByRole('checkbox').count(),1);
   assert.equal(await agreementRegion.evaluate(el=>el.clientHeight),tall,'Search does not resize the grid');
   await p.getByLabel('Search service').fill('');
   const row=agreementRegion.getByRole('checkbox',{name:'Select Service 0 for hosting',exact:true});
   await row.check();
   assert.ok(await refreshAgreement.isDisabled());
   await undoAgreement.click();
   await p.waitForFunction(()=>window.commands.includes('discard_service_edits'));
   assert.ok(!(await row.isChecked()));
   const refreshBefore=await p.evaluate(()=>window.commands.filter(x=>x==='refresh_services').length);
   await refreshAgreement.click();
   assert.equal(await p.evaluate(()=>window.commands.filter(x=>x==='refresh_services').length),refreshBefore+1);
   await row.check();
   await saveAgreement.click();
   await p.getByRole('navigation').getByRole('button',{name:'Overview',exact:true}).click();
   await p.waitForFunction(()=>document.querySelectorAll('.metric-card')[1].textContent.includes('1 confirmed'));
   await p.getByRole('navigation').getByRole('button',{name:'Agreements',exact:true}).click();
   await fixtureAgreement.check();
   await saveAgreement.click();
   await p.waitForFunction(()=>document.querySelector('[aria-label="Save agreement"]').disabled);
   await p.evaluate(()=>{window.testRuntimeReady=false;});
   await p.getByRole('navigation').getByRole('button',{name:'Runtime',exact:true}).click();
   await runtime.getByText('The bundled private fixtures have not passed the offline check.').waitFor();
   assert.equal(await nativeMode.isChecked(),true,'Preference is preserved when proof disappears');
   await p.getByRole('navigation').getByRole('button',{name:'Agreements',exact:true}).click();
   await p.getByText('Choose a compatible, verified runtime in Runtime.',{exact:true}).waitFor();
   assert.ok(!(await fixtureAgreement.isChecked())&&await fixtureAgreement.isDisabled(),'Ineligible saved service is unchecked and disabled in the draft');
   const blockedRow=fixtureAgreement.locator('xpath=ancestor::tr');
   await blockedRow.getByText(/Pending opt-out.*Saved with Kamaji/).waitFor();
   const savesBefore=await p.evaluate(()=>window.agreementSaves.length);
   await undoAgreement.click();
   assert.ok(!(await fixtureAgreement.isChecked())&&await fixtureAgreement.isDisabled(),'Undo restores the safe default');
   assert.equal(await p.evaluate(()=>window.agreementSaves.length),savesBefore,'No write while reviewing');
   await p.evaluate(()=>{window.testRuntimeReady=true;});
   await p.waitForFunction(()=>!document.querySelector('[aria-label="Select Service 14 for hosting"]').disabled,undefined,{timeout:10000});
   assert.equal(await fixtureAgreement.isChecked(),false,'Recovered readiness does not silently reselect');
   await fixtureAgreement.check();
   assert.ok(await fixtureAgreement.isChecked(),'Explicit reselection is allowed once eligible');
   await fixtureAgreement.uncheck();
   await saveAgreement.click();
   assert.equal(await p.evaluate(()=>window.agreementSaves.length),savesBefore+1,'Only explicit Save changes the agreement');
   assert.equal(await p.evaluate(()=>window.agreementSaves.at(-1).includes('synthetic-image-resize')),false);
   await p.getByRole('navigation').getByRole('button',{name:'Jobs & history',exact:true}).click();
   const toolbar=p.getByRole('group',{name:'Job controls',exact:true});
   const privateTools=toolbar.getByRole('group',{name:'Private pilot jobs',exact:true});
   assert.equal(await toolbar.getByRole('button').count(),5);
   assert.equal(await privateTools.getByRole('button').count(),2);
   assert.ok(await toolbar.getByRole('button',{name:'Pause new jobs',exact:true}).isDisabled());
   const toolbarLayout=await toolbar.evaluate(el=>{
    const rects=[...el.querySelectorAll('button')].map(b=>b.getBoundingClientRect());
    return {fit:el.scrollWidth<=el.clientWidth+1,oneRow:rects.every(b=>Math.abs(b.top-rects[0].top)<=2)};
   });
   assert.ok(toolbarLayout.fit);
   if(width===750)assert.ok(toolbarLayout.oneRow,'Five Job actions fit on one 750px row');
   const log=p.getByRole('region',{name:'Scrollable job history',exact:true});
   const logSize=await log.evaluate(el=>({height:el.clientHeight,scroll:el.scrollHeight>el.clientHeight&&el.scrollWidth<=el.clientWidth+1}));
   assert.ok(logSize.scroll);
   await p.getByRole('searchbox',{name:'Filter jobs',exact:true}).fill('0123456789abcdef0123456789abcdef');
   assert.equal(await log.locator('.job-log-row').count(),1);
   assert.deepEqual(await log.getByRole('columnheader').allTextContents(),['Time (UTC)','Service','Status','Job ID']);
   assert.match(await log.innerText(),/Data to Excel \(customer \/ Standalone\)\s+Not acknowledged/);
   const previousJobActions=await p.evaluate(()=>window.commands.filter(c=>c==='start_job'||c==='qualify_runtime'||c==='refresh').length);
   await p.getByRole('button',{name:'Refresh job history',exact:true}).click();
   await log.getByRole('cell',{name:'Completed / Kamaji acknowledged',exact:true}).waitFor();
   assert.equal(await p.getByRole('searchbox',{name:'Filter jobs',exact:true}).inputValue(),'0123456789abcdef0123456789abcdef');
   assert.equal(await p.evaluate(()=>window.commands.filter(c=>c==='start_job'||c==='qualify_runtime'||c==='refresh').length),previousJobActions);
   await p.getByRole('searchbox',{name:'Filter jobs',exact:true}).fill('fixture-17');
   assert.equal(await log.locator('.job-log-row').count(),1,'Filter retains matching job and its detail');
   assert.ok((await log.innerText()).includes('detail sequence 17'));
   assert.equal(await log.evaluate(el=>el.clientHeight),logSize.height,'Filtering keeps the fixed history grid height');
   await p.getByRole('searchbox',{name:'Filter jobs',exact:true}).fill('no matching fixture');
   await log.getByText('No reported jobs match this filter.').waitFor();
   assert.equal(await log.evaluate(el=>el.clientHeight),logSize.height,'Empty filter keeps the fixed history grid height');
   await p.getByRole('navigation').getByRole('button',{name:'Network',exact:true}).click();
   await p.getByLabel('Tunnel provider').selectOption('cloudflare');
   const network=p.locator('.network-panel');
   assert.equal(await network.locator('.network-tools').evaluate(e=>getComputedStyle(e).borderBottomWidth),'0px');
   const connection=network.getByRole('group',{name:'Synthetic Cloudflare tunnel profile'});
   const connect=connection.getByRole('button',{name:'Connect',exact:true});
   await connect.click();
   const connectModal=p.getByRole('dialog',{name:'Connect tunnel?'});
   await connectModal.getByText(/dedicated worker endpoint/).waitFor();
   assert.equal(await connectModal.getByRole('button',{name:'Cancel'}).evaluate(el=>document.activeElement===el),true);
   const center=await connectModal.evaluate(el=>{const b=el.getBoundingClientRect();return Math.abs(b.x+b.width/2-innerWidth/2)<2&&Math.abs(b.y+b.height/2-innerHeight/2)<2});
   assert.ok(center,'Connect confirmation centered');
   assert.equal(await connectModal.evaluate(e=>getComputedStyle(e).color),'rgb(52, 55, 61)');
   await p.keyboard.press('Escape');
   await connectModal.waitFor({state:'hidden'});
   assert.equal(await p.evaluate(()=>window.connectCommands.length),0);
   assert.equal(await connect.evaluate(el=>document.activeElement===el),true);
   await connect.click();
   await connectModal.getByRole('button',{name:'Continue'}).click();
   await p.waitForFunction(()=>window.connectCommands.length===1);
   assert.deepEqual(await p.evaluate(()=>window.connectCommands),[{action:'start_cloudflare_connector',profile_id:'cf1',confirm_dedicated_origin:true}]);
   const header=p.locator('.workspace-header');
   assert.equal(await header.getByLabel('Tunnel provider').count(),1);
   const refreshNetwork=async()=>{
    await network.getByRole('button',{name:'Connection',exact:true}).click();
    const check=header.getByRole('button',{name:'Check registration',exact:true});
    assert.equal(await check.evaluate(b=>b.title===b.getAttribute('aria-label')&&!!b.querySelector('svg')),true);
    await check.click();
    await network.getByRole('button',{name:'Saved profiles',exact:true}).click();
   };
   const grid=network.getByRole('region',{name:'Service channel grid'});
   const addChannel=network.getByRole('button',{name:'Add channel',exact:true});
   const gridHeight=await grid.evaluate(e=>e.clientHeight);
   assert.equal(await grid.count(),1,'Only one selected channel grid');
   assert.ok(await addChannel.isDisabled(),'Other provider reconnecting locks channels');
   assert.ok(await grid.getByRole('button',{name:'Edit channel Fixture 0'}).isDisabled());
   assert.ok(await grid.getByRole('button',{name:'Delete channel Fixture 0'}).isDisabled());
   await p.evaluate(()=>window.testProviders({running:true,profile_id:'cf1'},{}));
   await refreshNetwork();
   assert.ok(await addChannel.isDisabled(),'Cloudflare running locks channels');
   assert.equal(await grid.evaluate(e=>e.clientHeight),gridHeight);
   await p.evaluate(()=>window.testProviders({starting:true},{}));
   await refreshNetwork();
   assert.ok(await addChannel.isDisabled(),'Starting locks channels');
   await p.evaluate(()=>window.testProviders({},{}));
   await refreshNetwork();
   await network.getByRole('button',{name:'New profile',exact:true}).click();
   assert.equal(await grid.count(),1);
   assert.equal(await grid.evaluate(e=>e.clientHeight),gridHeight,'Draft reuses the same grid sizing');
   assert.ok(await addChannel.isDisabled(),'New profile draft cannot mutate channels');
   await network.getByRole('button',{name:'Cancel',exact:true}).click();
   await connection.getByRole('button',{name:'Edit',exact:true}).click();
   assert.ok(await addChannel.isDisabled(),'Registration/profile edit cannot mutate channels');
   assert.ok(await grid.getByRole('button',{name:'Delete channel Fixture 0'}).isDisabled());
   assert.equal(await grid.evaluate(e=>e.clientHeight),gridHeight);
   await network.getByRole('button',{name:'Cancel',exact:true}).click();
   await p.evaluate(()=>window.testSavedProfiles(false));
   await refreshNetwork();
   assert.ok(await addChannel.isDisabled(),'No saved profile cannot mutate channels');
   assert.equal(await grid.evaluate(e=>e.clientHeight),gridHeight);
   await p.evaluate(()=>window.testSavedProfiles(true));
   await refreshNetwork();
   assert.ok(await addChannel.isEnabled());
   assert.ok(await grid.evaluate(e=>e.clientHeight<e.scrollHeight&&e.scrollWidth<=e.clientWidth+1),'Grid scrolls vertically without clipping its actions');
   const count=network.getByRole('button',{name:'Add channel',exact:true});
   await count.click();
   const add=p.getByRole('dialog',{name:'Add channel'});
   await add.getByLabel('Channel name').fill('Abandoned draft');
   await add.getByRole('button',{name:'Cancel'}).click();
   assert.equal(await grid.getByText('Abandoned draft').count(),0);
   const key='microrunner:tunnel:channels:v1:cloudflare:cf1';
   assert.equal(await p.evaluate(k=>localStorage.getItem(k)===window.channelBefore,key),true,'Cancel does not save');
   await count.click();
   await add.getByLabel('Channel name').fill('New fixture');
   await add.getByLabel('Service ID').fill('new-fixture');
   await add.getByLabel('Public HTTPS URL').fill('https://proof.example.com/new');
   await add.getByRole('button',{name:'Save',exact:true}).click();
   await grid.getByText('New fixture',{exact:true}).waitFor();
   await grid.getByRole('button',{name:'Edit channel New fixture'}).click();
   const edit=p.getByRole('dialog',{name:'Edit channel'});
   await edit.getByLabel('Channel name').fill('Updated fixture');
   await edit.getByRole('button',{name:'Update',exact:true}).click();
   await grid.getByText('Updated fixture',{exact:true}).waitFor();
   await grid.getByRole('button',{name:'Delete channel Fixture 1',exact:true}).click();
   const remove=p.getByRole('dialog',{name:'Delete channel',exact:true});
   await remove.getByRole('button',{name:'Cancel'}).click();
   await grid.getByText('Fixture 1',{exact:true}).waitFor();
   await grid.getByRole('button',{name:'Delete channel Fixture 1',exact:true}).click();
   await remove.getByRole('button',{name:'Delete channel',exact:true}).click();
   await grid.getByText('Fixture 1',{exact:true}).waitFor({state:'detached'});
   await network.getByText('Service channels saved.',{exact:true}).waitFor();
   const persisted=await p.evaluate(k=>JSON.parse(localStorage.getItem(k)),key);
   assert.ok(persisted.some(x=>x.name==='Updated fixture')&&!persisted.some(x=>x.name==='Fixture 1'),'Confirmed modal actions save the existing connection immediately');
   assert.deepEqual(errors,[],`runtime errors at ${width}`);
   console.log(`PASS ${width}x${height} at ${deviceScaleFactor}x: all sections, scrolling, overflow, staged agreement and confirmed count`);
   if(width===750&&deviceScaleFactor===1){
    await p.evaluate(()=>window.addStorageFixture());
    await p.getByRole('button',{name:'Agreements',exact:true}).click();
    await p.getByRole('searchbox').fill('');
    const grid=p.getByRole('table');
    const stat=grid.getByRole('row').filter({hasText:'Static Web Hosting'});
    const tiny=grid.getByRole('row').filter({hasText:'Tiny Linux Hosting'});
    assert.equal(await stat.count(),1);
    await stat.getByRole('checkbox').check();
    await tiny.getByRole('checkbox').check();
    const sends=await p.evaluate(()=>window.agreementSaves.length);
    await p.getByRole('button',{name:'Save agreement',exact:true}).click();
    await p.getByText('Agreement not sent.',{exact:false}).waitFor();
    assert.equal(await grid.locator('tr.service-attributes-invalid').count(),2);
    assert.equal(await p.evaluate(()=>window.agreementSaves.length),sends);
    assert.equal(await stat.getByRole('checkbox').isChecked(),true);
    assert.equal(await tiny.getByRole('checkbox').isChecked(),true);
    await p.getByRole('searchbox').fill('no-matches');
    assert.equal(await grid.locator('tr.service-attributes-invalid').count(),2);
    await stat.getByRole('button',{name:'Choose and apply folder'}).click();
    await tiny.getByRole('button',{name:'Choose and apply folder'}).click();
    assert.equal(await tiny.getByRole('button',{name:'Retest service'}).count(),0);
    const bulkBefore=await p.evaluate(()=>window.commands.filter(c=>c==='qualify_runtime').length);
    await stat.getByRole('button',{name:'Retest service',exact:true}).click();
    await p.getByText('Kamaji could not start the Static Hosting retest (static_retest_not_configured).',{exact:true}).waitFor();
    assert.deepEqual(await p.evaluate(()=>window.staticRetestCommand),{action:'retest_static_service'});
    await p.evaluate(()=>{window.staticLocalRecorded=true;});
    await stat.getByRole('button',{name:'Retest service',exact:true}).click();
    await p.getByText('Local Static Hosting retest passed and Kamaji recorded it.',{exact:false}).waitFor();
    assert.equal(await p.evaluate(()=>window.commands.filter(c=>c==='qualify_runtime').length),bulkBefore);
    assert.equal(await p.evaluate(()=>window.agreementSaves.length),sends);
    await p.getByRole('searchbox').fill('');
    await p.getByRole('button',{name:'Save agreement',exact:true}).click();
    await p.waitForFunction(n=>window.agreementSaves.length===n+1,sends);
    assert.equal(await grid.locator('tr.service-attributes-invalid').count(),0);
   }
   await p.close();
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
