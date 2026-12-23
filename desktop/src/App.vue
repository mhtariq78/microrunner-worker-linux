<script setup>
import {computed,onMounted,onUnmounted,ref,shallowRef,watch,nextTick} from 'vue';
import {worker} from './worker-api.js';
import {createTelemetrySeries} from './linux-telemetry.js';
import {debianMemory} from './debian-service-memory.js';
import {browserPreview,nativeDesktop,closeNativeWindow,localKamajiEnrollment,tunnelDraftCommand} from './linux-bridge.js';
import {groupCloudflareProfiles} from './call-routes.js';
import {loadChannels,saveChannels,removeChannels,legacyChannels,channelHealth} from './channel-settings.js';
import ChannelEditor from './ChannelEditor.vue';
import { httpsAdminEnrollment } from './linux-bridge.js';
import HttpsAdminEnrollment from './HttpsAdminEnrollment.vue';
import DebianSystemSettings from './DebianSystemSettings.vue';
import NetworkInterfaceDialog from './NetworkInterfaceDialog.vue';
import WorkerSettings from './WorkerSettings.vue';
import EnrollmentLease from './EnrollmentLease.vue';
import KamajiLocalEnrollment from './KamajiLocalEnrollment.vue';
import {connectionProfile,readyProfile} from './connection-profile.js';
import ServiceRuntime from './ServiceRuntime.vue';
import VmSettings from './VmSettings.vue';
import ServiceLaneDetails from './ServiceLaneDetails.vue';
import PrivateTestPreferences from './PrivateTestPreferences.vue';
import brand from './assets/road-runner.png';
import ServicePerformance from './ServicePerformance.vue';
import SystemIndicators from './SystemIndicators.vue';
import HeaderAction from './HeaderAction.vue';
import GridToolbar from './GridToolbar.vue';
import GridFooter from './GridFooter.vue';
import StandardGrid from './StandardGrid.vue';
import {version as appVersion} from '../package.json';
const buildId=__WORKER_BUILD_ID__;
const tabs=['Overview','Pairing','Services & agreement','Network','Tunnels','Jobs & history','Service Performance','System Indicators','Health & diagnostics','Runtime','Settings','About'];
const menuLabel={'Overview':'Overview','Pairing':'Connection','Services & agreement':'Agreements','Network':'Network','Tunnels':'Tunnels','Jobs & history':'Jobs & history','Service Performance':'Performance','System Indicators':'System','Health & diagnostics':'Diagnostics','Runtime':'Runtime','Settings':'Settings','About':'About'};
const paneMeta={
 Overview:['Overview','Your worker, at a glance.'],
 Pairing:['Connect to Kamaji','Link this device and manage its enrollment lease.'],
 'Services & agreement':['Service hosting agreements','Choose what to offer; Kamaji checks eligibility.'],
 Network:['Network','View the Worker’s local addresses and interfaces.'],
 Tunnels:['Tunnels','Manage tunnel profiles and their service channels.'],
 'Jobs & history':['Jobs & history','Run checks and review activity on this device.'],
 'Service Performance':['Service performance','Review run counts and timing by service.'],
 'System Indicators':['System indicators','Device and connection trends from this session (up to 15 minutes).'],
 'Health & diagnostics':['Health & diagnostics','Review network, resource and Worker measurements.'],
 Runtime:['Service runtime','Preferences require verified readiness and do not authorize execution.'],
 Settings:['Settings','Manage this Worker’s profile and Debian system options.'],
 About:['About','Product and installed build information.'],
};
const runtimePanel=ref(null);
const vmSettings=ref(null);
const settingsTabs=[{id:'profile',label:'Worker Profile'},{id:'system',label:'System Settings'},{id:'vm',label:'Virtualization'}];
const settingsPanel=ref('profile');
function switchSettings(id){if(settingsPanel.value==='vm'&&id!=='vm'&&vmSettings.value?.dirty){vmSettings.value.showLeaveWarning();return false;}settingsPanel.value=id;return true;}
function settingsTabKey(event,id){
 const index=settingsTabs.findIndex(t=>t.id===id),last=settingsTabs.length-1;let pick;
 switch(event.key){
  case 'ArrowLeft':pick=settingsTabs[(index+last)%settingsTabs.length].id;break;
  case 'ArrowRight':pick=settingsTabs[(index+1)%settingsTabs.length].id;break;
  case 'Home':pick='profile';break;
  case 'End':pick=settingsTabs[last].id;break;
  default:return;
 }
 event.preventDefault();
 if(switchSettings(pick))document.getElementById('settings-tab-'+pick)?.focus();
}

const navGroups=[{label:'WORKSPACE',items:tabs.slice(0,6)},{label:'OBSERVABILITY',items:tabs.slice(6,9)},{label:'PREFERENCES',items:tabs.slice(9)}];
const navIcons=[
'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
'M8 7h9l-3-3 M16 17H7l3 3 M17 7l-3 3 M7 17l3-3',
'M9 4H5v17h14V4h-4 M9 3h6v4H9z M8 13l3 3 5-6',
'M12 3v6 M5 21v-6h14v6 M5 18h14 M9 9h6v6H9z',
'M4 8h13l-3-3 M20 16H7l3 3',
'M5 4h14v17H5z M8 8h8 M8 12h8 M8 16h5',
'M4 20h17 M7 16V9 M12 16V4 M17 16v-5',
'M3 12h4l3-7 4 14 3-7h4',
'M12 3l9 5v8l-9 5-9-5V8z M12 8v5 M12 16v1',
'M4 5h16v5H4z M4 14h16v5H4z M8 7v1 M8 16v1',
'M4 7h16 M4 17h16 M8 4v6 M16 14v6',
'M12 3a9 9 0 1 1 0 18a9 9 0 1 1 0-18 M12 11v6 M12 7v.1'
];
const lastUpdated=ref(null), refreshing=ref(false), snapshotStale=ref(false);
const updatedLabel=computed(()=>lastUpdated.value?lastUpdated.value.toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit'}):'Awaiting first update');
const selectedCount=computed(()=>serviceRows.value.filter(row=>row.enabled).length);
const agreedCount=computed(()=>serviceRows.value.filter(row=>row.agreed).length);
const previewCheckin=computed(()=>({
 checking:{label:'Checking in',detail:snap.value?.control?.dispatch_reported===false?'Kamaji accepted the latest check-in. Batch dispatch readiness is not reported.':'Kamaji accepted the latest check-in. Job dispatch is off.'},
 stale:{label:'Check-in stale',detail:'No verified check-in within 40 seconds. Do not infer workload readiness.'},
 unconfirmed:{label:'Check-in unconfirmed',detail:'Kamaji did not confirm the latest check-in. Do not infer workload readiness.'},
})[snap.value?.kamaji_checkin?.state] ?? null);
const nextStep=computed(()=>!snap.value?{title:'Waiting for worker',detail:'Open the desktop app to load live worker information.',tab:'Health & diagnostics',action:'Open diagnostics'}:previewCheckin.value?{title:snap.value?.control?.dispatch_reported===false?'Check workload readiness':'Job dispatch is off',detail:previewCheckin.value.detail,tab:'Health & diagnostics',action:'Open diagnostics'}:!linked.value?{title:'Connect this worker',detail:'Link your device to Kamaji to review available services.',tab:'Pairing',action:'Set up connection'}:!agreedCount.value?{title:'Review your hosting agreement',detail:'Choose the services you want to offer and save your selections.',tab:'Services & agreement',action:'Review agreements'}:{title:'Review network readiness',detail:'Check connection and route evidence before accepting customer traffic.',tab:'Tunnels',action:'Review tunnels'});

const networkView=ref('Saved profiles');
const profileSearch=ref(''),profileSort=ref('asc'),profileDialog=ref(null),removeProfileDialog=ref(null),profileEditing=ref(false);
let profileOpener=null,removeProfileOpener=null;
const tab=ref(tabs[0]), snap=shallowRef(null), error=ref(''), busy=ref(false);
const operatorProfile=ref(null);
const remoteAdmin=ref(false);
const managementAccess=computed(()=>nativeDesktop||remoteAdmin.value);
const agreementDialog=ref(null);
const reconnectDialog=ref(null),reconnectEmail=ref(''),reconnectBusy=ref(false),reconnectNote=ref(''),reconnectPending=ref(false);
const pairedAgreementServices=new Set(['image-reducer','word-to-pdf','synthetic-render','data-analytics']);
const profileReady=computed(()=>readyProfile(operatorProfile.value));
const initialLease=ref(false), initialUnit=ref('months'), initialAmount=ref(1), initialOnExpiry=ref('notify_and_relink');
const initialMax=computed(()=>initialUnit.value==='years'?3:36);
const showConnectionCode=ref(false), code=ref(''), provider=ref('tailscale_funnel'), filter=ref('');
const profileId=ref(null), description=ref(''), endpoint=ref(''), providerEntry=ref(''), removeCandidate=ref(null), profileOutcome=ref('');
const cloudflareSetup=computed(()=>provider.value==='cloudflare');
const chosenConnector=ref(null), lifecycleConfirm=ref(''), lifecycleDialog=ref(null);
const confirmations=Object.freeze({
 cloudflare:'Start the Cloudflare connector for this profile? Confirm its configured origin points only to the dedicated worker endpoint, never a portal, admin panel or unrelated local service.',
 tailscale:'Start a dedicated embedded Tailscale node? You will still have to approve this device in your browser. It does not publish any traffic on its own.',
 publish:'Publish the isolated Tailscale Funnel proof? Only the fixed proof page is public. It stays open until you stop it or the connection ends.'
});
async function confirmLifecycle(){
 if(!lifecycleDialog.value?.open||busy.value)return;
 const act=lifecycleConfirm.value,id=chosenConnector.value;
 closeLifecycle();
 const selected=profileRows.value.find(row=>row.id===id);
 if(act==='cloudflare'&&selected&&canConnect(selected)) await run(()=>worker.startCloudflare(id));
 if(act==='tailscale'&&(selected?canConnect(selected):id===null&&canEnrollUnbound.value)) await run(()=>worker.startTailscale(id));
 if(act==='publish'&&allow('embedded_tailscale')&&linked.value&&tsRuntime.value?.publish_available&&id===(tsRuntime.value?.profile_id??null)&&(!id||selected)) await run(()=>worker.publishTailscaleProof(id));
}
const cap=(key)=>snap.value?.capabilities?.[key]===true;
const allow=(key)=>!busy.value && cap(key);
const value=(v,fallback='Not measured')=>v ?? fallback;
const checkinLabel=computed(()=>{
 const verified=snap.value?.kamaji_checkin?.last_verified_epoch;
 if(Number.isSafeInteger(verified)&&verified>0)return new Date(verified*1000).toLocaleString();
 const stamp=snap.value?.health?.last_heartbeat;
 if(!stamp)return 'Not verified yet';
 const parsed=new Date(stamp);
 return Number.isNaN(parsed.getTime())?stamp:parsed.toLocaleString();
});
const connectionStatus=computed(()=>previewCheckin.value?.label ?? (linked.value?'Linked to Kamaji':value(snap.value?.pairing?.status,'Not linked')));
const jobStatus=ref('all'),jobRuntime=ref('all'),jobSort=ref('desc');
const jobDialog=ref(null),jobDetail=ref(null);let jobOpener=null;
const stampJob=n=>Number.isSafeInteger(n)?new Date(n*1000).toISOString().replace('.000Z','Z'):'';
const allJobRows=computed(()=>{
 const native=snap.value?.jobs?.native_rows;
 if(Array.isArray(native)){
  const label={success:"Verified success",failed:"Failed",timed_out:"Timed out",cancelled:"Cancelled",unconfirmed:"Unconfirmed result",running:"Running",queued:"Queued"};
  return native.map(r=>({id:r.job_id,service:r.service_id+" · "+r.runtime,status:label[r.outcome]??"Unknown",
    time:stampJob(r.finished_at??r.claimed_at??r.queued_at),runtime:r.runtime,source:'Kamaji ledger',queued:stampJob(r.queued_at),assigned:stampJob(r.assigned_at),claimed:stampJob(r.claimed_at),finished:stampJob(r.finished_at),verified:r.verified===true}));
 }
 const lines=(snap.value?.jobs?.history??'').split(/\r?\n/);
 const rows=[];
 for(let i=0;i<lines.length;i++){
  const line=lines[i]; if(!line.trim()||/^  (Job|Site) /.test(line))continue;
  const id=/^  (Job|Site) /.test(lines[i+1]??'')?lines[++i].trim().split(' ')[1]:'';
  const event=line.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)  (.+?)  (.+)$/);
  rows.push({time:event?.[1]??'',service:event?.[2]??'',status:event?.[3]??line,id,source:'Local history',runtime:''});
 }
 return rows;
});
const jobStatuses=computed(()=>[...new Set(allJobRows.value.map(r=>r.status))].sort());
const jobRuntimes=computed(()=>[...new Set(allJobRows.value.map(r=>r.runtime||'Not reported'))].sort());
const jobRows=computed(()=>allJobRows.value.filter(r=>(jobStatus.value==='all'||r.status===jobStatus.value)&&(jobRuntime.value==='all'||(r.runtime||'Not reported')===jobRuntime.value)&&(!filter.value.trim()||[r.time,r.service,r.status,r.id,r.runtime].join(' ').toLowerCase().includes(filter.value.trim().toLowerCase()))).sort((a,b)=>(jobSort.value==='asc'?1:-1)*a.time.localeCompare(b.time)));
function openJobDetails(row,event){jobDetail.value={...row};jobOpener=event.currentTarget;jobDialog.value?.showModal();}
function closedJobDetails(){jobDetail.value=null;const e=jobOpener;jobOpener=null;if(e?.isConnected)e.focus();}
const nativeRuns=computed(()=>{
 const rows=snap.value?.jobs?.native_rows;
 if(!Array.isArray(rows))return null;
 const stamp=n=>Number.isSafeInteger(n)?new Date(n*1000).toISOString().replace(".000Z","Z"):null;
 const outcomes={success:"acknowledged",failed:"failed",timed_out:"expired",cancelled:"cancelled",unconfirmed:"finished",running:"started",queued:"received"};
 return rows.map(r=>({source:"kamaji_receipt",scope:"customer",service_id:r.service_id,job_id:r.job_id,
   runtime:r.runtime,outcome:outcomes[r.outcome],queued_at:stamp(r.queued_at),received_at:null,
   started_at:stamp(r.claimed_at),finished_at:stamp(r.finished_at),acknowledged_at:r.verified&&r.outcome==="success"?stamp(r.finished_at):null,
   attempts:null,metrics:{receipt_elapsed_ms:Number.isSafeInteger(r.claimed_at)&&Number.isSafeInteger(r.finished_at)&&r.finished_at>=r.claimed_at?(r.finished_at-r.claimed_at)*1000:null}}));
});
const serviceRows=computed(()=>services.value?.rows ?? []);
const eligibilityFilter=ref('all'), agreementFilter=ref('all'), serviceSearch=ref('');
const serviceSort=ref('asc');
const agreementFiltersActive=computed(()=>eligibilityFilter.value!=='all'||agreementFilter.value!=='all'||!!serviceSearch.value.trim());
function clearAgreementFilters(){eligibilityFilter.value='all';agreementFilter.value='all';serviceSearch.value='';}
const serviceDetailId=ref(null),serviceDetailDialog=ref(null);
const serviceDetail=computed(()=>serviceRows.value.find(row=>row.id===serviceDetailId.value)??null);
let serviceDetailOpener=null;
function openServiceDetail(row,event){serviceDetailId.value=row.id;serviceDetailOpener=event.currentTarget;serviceDetailDialog.value?.showModal();}
function closeServiceDetail(){serviceDetailId.value=null;const opener=serviceDetailOpener;serviceDetailOpener=null;if(opener?.isConnected)opener.focus();}

const agreementPendingCount=computed(()=>serviceRows.value.filter(row=>typeof row.agreed==='boolean'&&!!row.enabled!==row.agreed).length);
const filteredServices=computed(()=>{
 const terms=serviceSearch.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
 return serviceRows.value.filter(row=>{
  if(row.attribute_errors?.length)return true;
  if(eligibilityFilter.value==='eligible'&&row.eligible!==true)return false;
  if(eligibilityFilter.value==='non-eligible'&&row.eligible!==false)return false;
  if(agreementFilter.value==='opted'&&!row.enabled)return false;
  if(agreementFilter.value==='non-opted'&&row.enabled)return false;
  if(agreementFilter.value==='agreed'&&!row.agreed)return false;
  const key=(row.label+' '+row.id).toLowerCase().replace(/[-_]+/g,' ');
  return terms.every(term=>key.includes(term.replace(/[-_]+/g,' ')));
 }).sort((a,b)=>(serviceSort.value==='asc'?1:-1)*String(a.label??a.id).localeCompare(String(b.label??b.id)));
});

const nativeAgreement=shallowRef(null);
const services= computed(()=>managementAccess.value && nativeAgreement.value ? nativeAgreement.value : snap.value?.services);
watch(serviceDetail,row=>{if(!row&&serviceDetailDialog.value?.open)serviceDetailDialog.value.close()});
const servicePaths=shallowRef({});
const attributePicker=ref(null),attributePickerErrors=ref({});
async function readServicePaths(){
 if(tab.value!=='Services & agreement')return;
 try{
  const result=await worker.settings({action:'snapshot'});
  if(tab.value==='Services & agreement'&&!attributePicker.value)servicePaths.value=result?.service_paths??{};
 }catch{}
}
async function chooseServicePath(id){
 if(attributePicker.value||busy.value||services.value?.busy)return;
 attributePicker.value=id;
 attributePickerErrors.value={...attributePickerErrors.value,[id]:''};
 try{
  const result=await worker.settings({action:'pick_service_path',service:id});
  servicePaths.value=result?.service_paths??{};
 }catch(e){attributePickerErrors.value={...attributePickerErrors.value,[id]:String(e?.message??e)};}
 finally{attributePicker.value=null;}
}
watch(tab,()=>{void readServicePaths();});
 const agreementRuntime=shallowRef(null), agreementRuntimeLoading=ref(false);
let agreementRuntimeEpoch=0;
async function readAgreementRuntime(){
 if(tab.value!=='Services & agreement'||agreementRuntimeLoading.value)return;
 const epoch=agreementRuntimeEpoch;
 agreementRuntimeLoading.value=true;
 try {
  const result=await worker.runtimeSnapshot();
  if(tab.value==='Services & agreement'&&epoch===agreementRuntimeEpoch)agreementRuntime.value=result;
 }catch{if(epoch===agreementRuntimeEpoch)agreementRuntime.value=null;}
 finally{if(epoch===agreementRuntimeEpoch)agreementRuntimeLoading.value=false;}
}
watch([tab,()=>snap.value?.pairing?.worker_id],()=>{
 agreementRuntimeEpoch++;agreementRuntime.value=null;agreementRuntimeLoading.value=false;
 void readAgreementRuntime();
});
const linked=computed(()=>snap.value?.pairing?.linked===true);
const leaseNotice=ref(false), leaseStatus=shallowRef(null);
const knownLocalId=ref(null);
const workerId=computed(()=>snap.value?.pairing?.worker_id??knownLocalId.value);
let identityBusy=false;
async function readLocalIdentity(){
 if(!managementAccess.value||identityBusy)return;
 identityBusy=true;
 try{
  const result=await localKamajiEnrollment({action:'status'});
  if(/^[a-f0-9]{32}$/.test(result?.worker_id??''))knownLocalId.value=result.worker_id;
 }catch{/* No identity claim without a verified local reply. */}
 finally{identityBusy=false;}
}
async function enrollmentConfirmed(){
 await readLocalIdentity();
 void run(worker.snapshot,true);
 void checkLeaseNotice();
}
const leaseExpiry=computed(()=>{const until=leaseStatus.value?.expires_at??snap.value?.enrollment_lease?.expires_at??snap.value?.authorization_until;return Number.isSafeInteger(until)&&until>0?new Date(until*1000).toLocaleString():'Not available';});
let leaseTimer, previousLease=null, dismissedLease='';
function readLeaseNotice(view){
 if(!view||!Number.isSafeInteger(view.revision)||!Number.isSafeInteger(view.expires_at)||!Number.isSafeInteger(view.server_time))return;
 if(previousLease&&(view.revision<previousLease.revision||
   view.revision===previousLease.revision&&view.server_time<previousLease.server_time))return;
 previousLease=view; leaseStatus.value=view;
 clearTimeout(leaseTimer);
 const tag=view.revision+':'+view.expires_at;
 leaseNotice.value=!view.active&&view.on_expiry==='notify_and_relink'&&tag!==dismissedLease;
 if(view.active)leaseTimer=setTimeout(checkLeaseNotice,Math.min(2147483000,Math.max(1500,(view.expires_at-view.server_time)*1000+1000)));
}
async function checkLeaseNotice(){
 const id=workerId.value;if(!id)return;
 try{const view=await worker.enrollmentLease({action:'status'});if(id===workerId.value)readLeaseNotice(view)}
 catch{if(id===workerId.value&&previousLease?.active){clearTimeout(leaseTimer);leaseTimer=setTimeout(checkLeaseNotice,60000);}}
}
function dismissLeaseNotice(){
 if(previousLease)dismissedLease=previousLease.revision+':'+previousLease.expires_at;
 leaseNotice.value=false;
}
watch([workerId,linked],([id],[old])=>{
 if(id!==old){clearTimeout(leaseTimer);previousLease=null;leaseStatus.value=null;leaseNotice.value=false;dismissedLease='';}
 if(id&&managementAccess.value)void checkLeaseNotice();
});
const agreementsConnected=computed(()=>managementAccess.value ? snap.value?.kamaji_checkin?.state==='checking' : linked.value);
const canRefreshServices=computed(()=>agreementsConnected.value&&!services.value?.busy&&!services.value?.dirty&&(managementAccess.value||allow('services')||(!nativeDesktop&&!!workerId.value)));
let agreementRead=0;
watch([workerId,agreementsConnected,managementAccess],()=>{agreementRead++;nativeAgreement.value=null;},{flush:'sync'});
async function refreshAgreements(){
 if(!managementAccess.value){return run(worker.snapshot);}
 if(!canRefreshServices.value)return;
 const ticket=++agreementRead;
 const prior=nativeAgreement.value;
 nativeAgreement.value={rows:prior?.rows??[],known:false,busy:true,status:'Fetching hosting agreements from Kamaji…'};
 try {
  const result=await localKamajiEnrollment({action:'agreements'});
  if(ticket!==agreementRead)return;
  const view=result?.agreements;
  if(result?.state!=='agreements_view'||!workerId.value||result.worker_id!==workerId.value||
      !Number.isSafeInteger(view?.revision)||!Array.isArray(view.rows))throw new Error('Agreements could not be verified.');
  if(prior?.revision!=null&&view.revision<prior.revision)throw new Error('Older agreement.');
  nativeAgreement.value={revision:view.revision,busy:false,known:true,status:'Hosting agreements verified by Kamaji.',rows:view.rows.map(row=>({
   ...row,enabled:row.agreed,adjustable:pairedAgreementServices.has(row.id)&&(row.eligible===true||row.agreed===true),state:row.agreed?'Opted in':'Not opted in',
  }))};
 } catch {
  if(ticket===agreementRead)nativeAgreement.value={revision:prior?.revision,busy:false,known:false,rows:[],
   status:'Kamaji agreements could not be verified. Refresh to try again.'};
 }
}
let openAgreementRefresh=false;
watch([tab,agreementsConnected,busy,workerId,managementAccess],()=>{
 if(!['Services & agreement','Service Performance'].includes(tab.value)||!agreementsConnected.value||(managementAccess.value&&!workerId.value)){openAgreementRefresh=false;return;}
 if(openAgreementRefresh||!canRefreshServices.value)return;
 openAgreementRefresh=true;
 void refreshAgreements();
});
const draftRegistry=shallowRef(null),draftBusy=ref(false),draftMode=ref(false),draftRevision=ref(null);
let draftRead=0;
const canDraft=computed(()=>managementAccess.value&&draftRegistry.value?.can_manage_drafts===true);
function acceptDraftView(value){
 if(value?.schema!==1||!Number.isSafeInteger(value.revision)||value.revision<0||value.can_connect!==false||
    typeof value.can_manage_drafts!=='boolean'||!Array.isArray(value.profiles)||value.profiles.length>8)throw new Error('Protected tunnel drafts unavailable.');
 const rows=value.profiles.map(r=>{
  if(!/^[a-f0-9]{32}$/.test(r.id)||!['cloudflare','tailscale_funnel'].includes(r.provider)||typeof r.description!=='string'||typeof r.endpoint!=='string'||r.state!=='Draft'||r.route_verified!==false||!Array.isArray(r.channels)||r.channels.length>16)throw new Error('Invalid draft profile.');
  return {id:'draft:'+r.id,draft_id:r.id,draft:true,provider:r.provider,description:r.description,endpoint:r.endpoint,channels:r.channels.map(c=>({name:c.name,service:c.service,url:c.url})),credential_configured:r.credential_configured===true};
 });
 if(new Set(rows.map(r=>r.id)).size!==rows.length)throw new Error('Duplicate profile.');
 draftRegistry.value={revision:value.revision,can_manage_drafts:value.can_manage_drafts,profiles:rows};
}
async function refreshDrafts(){
 if(browserPreview||draftBusy.value)return;
 const ticket=++draftRead;
 try{const result=await tunnelDraftCommand({action:'tunnel-drafts',mode:'status'});if(ticket===draftRead)acceptDraftView(result);}
 catch{if(ticket===draftRead)draftRegistry.value=null;}
}
async function mutateDraft(command,expected){
 if(!canDraft.value||draftBusy.value||!Number.isSafeInteger(expected)||expected!==draftRegistry.value.revision){profileOutcome.value='Drafts changed. Refresh and reopen the form.';return false;}
 draftBusy.value=true;draftRead++;profileOutcome.value='';
 try{
  const result=await tunnelDraftCommand({action:'tunnel-drafts',...command,expected_revision:expected});
  if(result?.revision!==expected+1)throw new Error('Draft change not confirmed.');
  acceptDraftView(result);
  profileOutcome.value='Draft saved on this Worker; no routes published.';
  return true;
 }catch{profileOutcome.value='Draft change not confirmed. Refresh the list and review.';return false;}
 finally{draftBusy.value=false;}
}
watch(tab,next=>{if(next==='Tunnels')void refreshDrafts();});
watch(remoteAdmin,(now,old)=>{if(old&&!now&&tab.value==='Tunnels'){profileDialog.value?.close();removeProfileDialog.value?.close();channelEditor.value?.close();void refreshDrafts();}});
const canEditProfile=row=>!!row&&(row.draft?canDraft.value&&!draftBusy.value:allow('tunnel_profiles')&&!ownActive(row));
const canNewProfile=computed(()=>canDraft.value&&!draftBusy.value||allow('tunnel_profiles'));
const listedProfiles=computed(()=>(snap.value?.network?.profiles ?? []).filter(p=>p.provider===provider.value));
const cfProfiles=computed(()=>groupCloudflareProfiles((snap.value?.network?.profiles ?? []).filter(p=>p.provider==='cloudflare'),cfRuntime.value?.profile_id));
const profileRows=computed(()=>[...(provider.value==='cloudflare'?cfProfiles.value.profiles:listedProfiles.value),...(draftRegistry.value?.profiles??[]).filter(row=>row.provider===provider.value)]);
const filteredProfiles=computed(()=>profileRows.value.filter(row=>[row.description,row.endpoint,rowState(row)].join(' ').toLowerCase().includes(profileSearch.value.trim().toLowerCase())).sort((a,b)=>(profileSort.value==='asc'?1:-1)*String(a.description).localeCompare(String(b.description))));
const cfGroup=computed(()=>cfProfiles.value.primary);
const groupRuntime=computed(()=>cfGroup.value?ownRuntime(cfGroup.value):null);
const channelVersion=ref(0), channelProfileId=ref(null);
const channelEditor=ref(null);
async function openChannels(row,event){
 const opener=event.currentTarget;
 channelProfileId.value=row.id;
 await nextTick();
 if(selectedChannelProfile.value?.id===row.id)channelEditor.value?.open(opener);
}
const selectedChannelProfile=computed(()=>profileRows.value.find(row=>row.id===channelProfileId.value)??null);
watch(()=>selectedChannelProfile.value?.id,(id,old)=>{if(old&&id!==old)channelEditor.value?.close()});

const channelKey=(provider,id)=>provider+':'+id;
function channelsFor(row){
 if(row.draft)return row.channels;
 void channelVersion.value;
 const fallback=legacyChannels(snap.value?.network?.profiles??[],cfGroup.value?.id,row.id);
 return loadChannels(window.localStorage,channelKey(row.provider,row.id),fallback);
}

const settingsTunnels=()=> (snap.value?.network?.profiles??[]).filter(row=>row.endpoint && row.id)
 .map(row=>({provider:row.provider,endpoint:row.endpoint,channels:channelsFor(row)}))
 .filter((row,i,all)=>all.findIndex(other=>other.provider===row.provider&&other.endpoint===row.endpoint)===i)
 .slice(0,8);
function applySettingsChannels(doc){
 for(const profile of snap.value?.network?.profiles??[]){
   const selected=doc.tunnels?.find(t=>t.provider===profile.provider&&t.endpoint===profile.endpoint);
   if(selected)try{saveChannels(window.localStorage,channelKey(profile.provider,profile.id),selected.channels)}catch{}
 }
 channelVersion.value++;
}

function routeFacts(row,channel){
 if(row.draft)return ['Draft · No route published or verified'];
 const network=snap.value?.network;
 return channelHealth(channel,{managed:row.provider==='cloudflare'&&cfGroup.value?.id===row.id,running:ownRuntime(row)?.running===true,
  reports:network?.streaming_routes,acknowledged:network?.streaming_reported===true,customerRoutes:network?.customer_routes,
  privateMode:network?.managed_call_runtime==='private_running'});
}
async function persistChannels(row,items,expected){
 if(!row || !canMutateChannels.value || row.id!==selectedChannelProfile.value?.id || row.provider!==provider.value)return false;
 if(row.draft)return mutateDraft({mode:'channels',profile_id:row.draft_id,channels:items},expected);
 try {
  saveChannels(window.localStorage,channelKey(row.provider,row.id),items);
  channelVersion.value++;
  profileOutcome.value='Service channels saved.';
  return true;
 } catch { return false; }
}
const tsRuntime=computed(()=>snap.value?.network?.tailscale);
const cfRuntime=computed(()=>snap.value?.network?.cloudflare);
const providerTransition=computed(()=>[cfRuntime.value,tsRuntime.value].some(state=>
 state?.running||state?.starting||state?.retrying||state?.reconnecting||state?.startup_pending||
 state?.approval_available||state?.publish_available||/^(starting|connecting|reconnecting)\b/i.test(state?.status??'')));
const channelLock=computed(()=>{
 if(networkView.value!=='Saved profiles'||profileEditing.value)return 'Finish or cancel the profile form to change channels.';
 if(!selectedChannelProfile.value)return 'Save a tunnel profile before adding channels.';
 if(selectedChannelProfile.value.draft)return canDraft.value?'':'Draft changes require an approved Admin.';
 if(providerTransition.value||lifecycleConfirm.value)return 'Stop all connections and wait for them to settle before changing channels.';
 if(!allow('tunnel_profiles'))return 'Channel changes are temporarily unavailable.';
 return '';
});
const canMutateChannels=computed(()=>!channelLock.value);
const activeConnections=computed(()=>[tsRuntime.value,cfRuntime.value].filter(runtime=>runtime?.running===true).length);
const canEnrollUnbound=computed(()=>allow('embedded_tailscale')&&linked.value&&!tsRuntime.value?.running&&!tsRuntime.value?.startup_pending&&!profileRows.value.some(row=>!row.draft));
const runtimeFor=(row)=>row.provider==='cloudflare'?cfRuntime.value:tsRuntime.value;
const ownRuntime=(row)=>!row.draft&&runtimeFor(row)?.profile_id===row.id ? runtimeFor(row):null;
const ownActive=(row)=>ownRuntime(row)?.running===true || ownRuntime(row)?.retrying===true;
const funnelOrigin=(row)=>/^https:\/\/[a-z0-9.-]+\.ts\.net$/.test(row.endpoint);
const canConnect=(row)=>!row.draft&&linked.value&&!runtimeFor(row)?.running&&!runtimeFor(row)?.retrying&&(row.provider==='cloudflare'?allow('cloudflare_connector'):allow('embedded_tailscale')&&funnelOrigin(row)&&!tsRuntime.value?.startup_pending);
function clearLifecycle(){lifecycleConfirm.value='';chosenConnector.value=null;}
function closeLifecycle(){lifecycleDialog.value?.close();}
function confirmProfile(action,id=null){
 if(lifecycleDialog.value?.open)return;
 chosenConnector.value=id;removeCandidate.value=null;lifecycleConfirm.value=action;
 lifecycleDialog.value?.showModal();
}
const confirmLabel=computed(()=>profileRows.value.find(row=>row.id===chosenConnector.value)?.description);
function rowState(row){
 if(row.draft)return 'Draft · Not connected';
 const state=ownRuntime(row);
 if(row.provider==='tailscale_funnel'&&!funnelOrigin(row))return 'Use the node HTTPS address on port 443';
 if(state?.retrying)return 'Reconnecting';
 if(state?.proof_open)return 'Proof listening';
 if(state?.running)return state.approval_available?'Approval needed':'Running';
 if(state?.error_phase || (row.provider==='cloudflare'&&state?.status?.includes('error')))return 'Connection error';
 return runtimeFor(row)?.running?'Another profile is running':'Not running';
}
const telemetrySeries=createTelemetrySeries();
let snapshotGeneration=0;
async function run(action,quiet=false){
 if(quiet){
  if(busy.value||refreshing.value)return;
  refreshing.value=true;const generation=snapshotGeneration;
  try{const result=await action();if(!busy.value&&generation===snapshotGeneration){snap.value=telemetrySeries.accept(result);lastUpdated.value=new Date();snapshotStale.value=false;}}
  catch{if(!snap.value)error.value='Unable to reach the worker. Open the desktop app or check Diagnostics.';else {snap.value=telemetrySeries.age(snap.value);snapshotStale.value=true;}}
  finally{refreshing.value=false;}
  return;
 }
 if(busy.value)return;
 busy.value=true;snapshotGeneration++;error.value='';
 try{snap.value=telemetrySeries.accept(await action());lastUpdated.value=new Date();snapshotStale.value=false;return true;}
 catch{error.value='This action could not be completed. Check the worker connection in Diagnostics, then try again.';return false;}
 finally{busy.value=false;}
}
async function readRemoteAccess(){
 if(nativeDesktop||browserPreview)return;
 const previous=remoteAdmin.value;
 try{const result=await localKamajiEnrollment({action:'capabilities'});remoteAdmin.value=result?.role==='admin'&&result?.can_manage===true;}
 catch{remoteAdmin.value=false;}
 if(remoteAdmin.value&&!previous){await readLocalIdentity();void checkLeaseNotice();if(tab.value==='Services & agreement')void refreshAgreements();}
 if(previous&&!remoteAdmin.value){nativeAgreement.value=null;leaseStatus.value=null;knownLocalId.value=null;reconnectPending.value=false;reconnectEmail.value='';reconnectDialog.value?.close();}
}
async function remoteReconnect(check=false){
 if(!remoteAdmin.value||reconnectBusy.value||!workerId.value)return;
 if(!check&&!reconnectEmail.value.trim())return;
 const id=workerId.value;
 reconnectBusy.value=true;reconnectNote.value='';
 const command=check?{action:'check-relink'}:{action:'relink',email:reconnectEmail.value.trim()};
 reconnectEmail.value='';reconnectDialog.value?.close();
 try{
  const result=await localKamajiEnrollment(command);
  if(!remoteAdmin.value||id!==workerId.value)return;
  if(result?.worker_id!==id){reconnectPending.value=false;throw new Error('Existing Worker identity not confirmed. Use the physical console.');}
  reconnectPending.value=['pending_approval','relink_requesting'].includes(result.state);
  reconnectNote.value=({pending_approval:'Waiting for Kamaji Admin approval of this same Worker.',relink_requesting:'Signed reconnection request is pending.',checking:'Kamaji accepted this Worker check-in.',registered:'Existing identity retained; check connection again.',email_reverification_required:'Email recovery requires the physical Worker console.',rejected:'Kamaji declined reconnection.',expired:'The approval window expired.'})[result.state]??'Kamaji could not confirm reconnection.';
  if(result.state==='checking'){void run(worker.snapshot,true);void checkLeaseNotice();}
 }catch(e){reconnectNote.value=String(e?.message??e);}
 finally{reconnectBusy.value=false;}
}
const canEditAgreement=computed(()=>managementAccess.value&&agreementsConnected.value&&!!workerId.value&&services.value?.known&&!busy.value&&!services.value?.busy);
function discardManagedAgreement(){
 const old=nativeAgreement.value;if(!old)return;
 nativeAgreement.value={...old,dirty:false,rows:old.rows.map(r=>({...r,enabled:r.agreed}))};
}
async function saveManagedAgreement(){
 if(!canEditAgreement.value||!nativeAgreement.value?.dirty)return;
 agreementDialog.value?.close();
 const id=workerId.value,old=nativeAgreement.value,ticket=++agreementRead;
 const enable=old.rows.filter(r=>r.enabled&&!r.agreed).map(r=>r.id);
 const disable=old.rows.filter(r=>!r.enabled&&r.agreed).map(r=>r.id);
 if(!enable.length&&!disable.length)return;
 nativeAgreement.value={...old,busy:true,status:'Saving the reviewed selections with Kamaji.'};
 try{
  const result=await localKamajiEnrollment({action:'agreement-save-set',worker:id,enable,disable,revision:old.revision});
  if(ticket!==agreementRead||id!==workerId.value||!managementAccess.value)return;
  const view=result?.agreements;
  const selected=old.rows.filter(r=>r.enabled).map(r=>r.id).sort();
  const actual=Array.isArray(view?.rows)?view.rows.filter(r=>r.agreed===true).map(r=>r.id).sort():null;
  if(result?.state!=='agreements_view'||result.worker_id!==id||view.revision!==old.revision+1||JSON.stringify(actual)!==JSON.stringify(selected))throw new Error('Unverified agreement result');
  nativeAgreement.value={known:true,busy:false,dirty:false,revision:view.revision,status:'Hosting agreements confirmed by Kamaji.',rows:view.rows.map(r=>({...r,enabled:r.agreed,adjustable:pairedAgreementServices.has(r.id)&&(r.eligible===true||r.agreed===true),state:r.agreed?'Opted in':'Not opted in'}))};
 }catch{if(ticket===agreementRead)nativeAgreement.value={...old,busy:false,known:false,dirty:false,status:'The save was not confirmed. Refresh current agreements before another change.',rows:old.rows.map(r=>({...r,enabled:r.agreed,adjustable:false}))};}
}
async function stageAgreement(row,event){
 const box=event.target;
 if(managementAccess.value){
  if(!canEditAgreement.value||!row.adjustable){box.checked=row.enabled;return;}
  const rows=nativeAgreement.value.rows.map(r=>r.id===row.id?{...r,enabled:box.checked}:r);
  nativeAgreement.value={...nativeAgreement.value,rows,dirty:rows.some(r=>r.enabled!==r.agreed)};
  return;
 }
 if(!await run(()=>worker.stageService(row.id,box.checked)))box.checked=row.enabled;
}
async function sendConnection(){
 if(!allow('pairing'))return;
 if(initialLease.value&&(!Number.isInteger(initialAmount.value)||initialAmount.value<1||initialAmount.value>initialMax.value))return;
 const requestedLease=initialLease.value?{unit:initialUnit.value,amount:initialAmount.value,on_expiry:initialOnExpiry.value}:null;
 try {
   const profile=connectionProfile(await worker.settings({action:'snapshot'}));
   operatorProfile.value=profile;
   if(!readyProfile(profile)){error.value='Complete and save Worker Profile in Settings first.';return;}
   if(await run(()=>worker.requestPairingEmail(profile.email,profile,requestedLease)))showConnectionCode.value=true;
 }catch(e){error.value=String(e?.message??e);}
}
watch(tab,async next=>{
 if(next!=='Pairing'||nativeDesktop)return;
 try{const p=connectionProfile(await worker.settings({action:'snapshot'}));if(tab.value==='Pairing')operatorProfile.value=p;}catch{operatorProfile.value=null;}
});
const internetMarker=computed(()=>{
 const s=snap.value;
 const sample=s?.system_indicators;
 const age=sample?.sample_age_seconds;
 if(typeof age==='number'&&Number.isFinite(age)&&age>=0&&age<=15){
  const state=sample?.latest?.internet;
  if(state==='connected')return {verified:true,label:'Connected',detail:'Fresh Worker connectivity sample'};
  if(state==='limited'||state==='disconnected')return {verified:false,label:state==='limited'?'Limited':'Disconnected',detail:'Fresh Worker connectivity sample'};
 }
 if(s?.kamaji_checkin?.state==='checking')return {verified:true,label:'Connected',detail:'Verified by the latest Worker check-in to Kamaji'};
 return {verified:false,label:'Not verified',detail:'No fresh external connectivity check from the Worker'};
});
const networkSnapshot=ref(null);
// Documentation-only addresses and simulated status; never used by native or shared HTTPS.
const previewNetwork={ips:['192.0.2.16'],interfaces:[{name:'enp0s3',link:'Up',wireless:false,ipv4:['192.0.2.16']},{name:'wlan0',link:'Disconnected',wireless:true,ipv4:[]}]};
const shownNetwork=computed(()=>browserPreview?previewNetwork:networkSnapshot.value);
const shownInternet=computed(()=>browserPreview?{verified:true,label:'Sample: connected',detail:'Simulated connectivity for UI review only'}:internetMarker.value);
const networkSettingsDialog=ref(null);
const networkLoading=ref(false);
let networkReadGeneration=0;
async function refreshLocalNetwork(){
 const generation=++networkReadGeneration;
 networkLoading.value=true;
 try {
  const sys=(await worker.systemSettings())?.system;
  if(generation!==networkReadGeneration)return;
  const ips=Array.isArray(sys?.lan_ipv4)?sys.lan_ipv4.filter(ip=>typeof ip==='string'&&/^(?:[0-9]{1,3}\.){3}[0-9]{1,3}$/.test(ip)).slice(0,16):[];
  const interfaces=Array.isArray(sys?.interfaces)?sys.interfaces.filter(row=>typeof row?.name==='string'&&row.name!=='lo').slice(0,32):[];
  networkSnapshot.value={ips,interfaces};
 } catch {
  if(generation===networkReadGeneration)networkSnapshot.value=null;
 } finally {
  if(generation===networkReadGeneration)networkLoading.value=false;
 }
}
watch(tab,next=>{networkReadGeneration++;networkLoading.value=false;networkSnapshot.value=null;if(next==='Network'&&!browserPreview)void refreshLocalNetwork();});
function sendPair(){ if(!allow('pairing'))return; const v=code.value.trim(); code.value=''; return run(()=>worker.verifyPairingCode(v)); }
function resetProfile(){draftMode.value=false;draftRevision.value=null;profileId.value=null;description.value='';endpoint.value='';providerEntry.value='';removeCandidate.value=null;}
function changeProvider(){profileDialog.value?.close();removeProfileDialog.value?.close();resetProfile();channelProfileId.value=null;networkView.value='Saved profiles';profileOutcome.value='';profileSearch.value='';clearLifecycle();}
function editProfile(row,event){
 if((row?!canEditProfile(row):!canNewProfile.value)||profileEditing.value)return;
 resetProfile();draftMode.value=row?row.draft===true:canDraft.value;draftRevision.value=draftMode.value?draftRegistry.value.revision:null;profileOutcome.value='';profileOpener=event?.currentTarget??null;
 if(row){profileId.value=row.id;description.value=row.description;endpoint.value=row.endpoint;}
 profileEditing.value=true;profileDialog.value?.showModal();
}
function closedProfile(){
 profileEditing.value=false;resetProfile();
 const opener=profileOpener;profileOpener=null;if(opener?.isConnected)opener.focus();
}
function requestRemoveProfile(row,event){
 if(!canEditProfile(row)||(!row.draft&&(providerTransition.value||lifecycleConfirm.value)))return;
 draftRevision.value=row.draft?draftRegistry.value.revision:null;removeCandidate.value=row;removeProfileOpener=event.currentTarget;removeProfileDialog.value?.showModal();
}
function closedRemoveProfile(){removeCandidate.value=null;const opener=removeProfileOpener;removeProfileOpener=null;if(opener?.isConnected)opener.focus();}
async function saveProfile(){
 if(draftMode.value?!canDraft.value:!allow('tunnel_profiles'))return;
 const active=provider.value;
 const editing=profileId.value;
 const oldIds=new Set(listedProfiles.value.map(p=>p.id));
 const entry=providerEntry.value.trim();providerEntry.value='';
 const data={provider:active,description:description.value.trim(),endpoint:endpoint.value.trim(),...(profileId.value?{profile_id:profileId.value}:{}),...(active==='cloudflare' && entry?{provider_entry:entry}:{})};
 profileOutcome.value='';
 if(draftMode.value){
  const draft=editing?draftRegistry.value?.profiles.find(r=>r.id===editing):null;
  if(editing&&!draft)return;
  const {profile_id,...fields}=data;
  if(await mutateDraft({mode:'save',...fields,...(draft?{profile_id:draft.draft_id}:{})},draftRevision.value)){
    profileDialog.value?.close();resetProfile();networkView.value='Saved profiles';
  }
  return;
 }
 if(await run(()=>worker.saveTunnelProfile(data))){
  channelProfileId.value=editing??listedProfiles.value.find(p=>!oldIds.has(p.id))?.id??null;
  profileDialog.value?.close();resetProfile();profileOutcome.value='Connection saved. This does not verify the routes.';networkView.value='Saved profiles';
 }
}
async function removeProfile(){
 if(!removeCandidate.value||!canEditProfile(removeCandidate.value))return;
 if(removeCandidate.value.draft){
   if(await mutateDraft({mode:'remove',profile_id:removeCandidate.value.draft_id},draftRevision.value)){removeProfileDialog.value?.close();resetProfile();profileOutcome.value='Draft removed.';}
   return;
 }
 if(providerTransition.value||lifecycleConfirm.value)return;
 const id=removeCandidate.value.id;profileOutcome.value='';
 if(await run(()=>worker.removeTunnelProfile(provider.value,id))){try{removeChannels(window.localStorage,channelKey(provider.value,id));}catch{} channelVersion.value++;removeProfileDialog.value?.close();resetProfile();profileOutcome.value='Profile removed on this device.';}
}
function switchNetwork(name){networkView.value=name;closeLifecycle();profileDialog.value?.close();removeProfileDialog.value?.close();removeCandidate.value=null;}
const closeDialog=ref(null);
function openCloseDialog(){if(nativeDesktop&&!closeDialog.value?.open)closeDialog.value?.showModal();}
async function confirmClose(){
 closeDialog.value?.close();
 try{await closeNativeWindow();}catch(e){error.value=String(e?.message??e);}
}
function switchTab(name){if(tab.value==='Settings'&&settingsPanel.value==='vm'&&name!=='Settings'&&vmSettings.value?.dirty){vmSettings.value.showLeaveWarning();return;}tab.value=name;code.value='';providerEntry.value='';removeCandidate.value=null;closeLifecycle();}
let timer;onMounted(()=>{run(worker.snapshot);void readLocalIdentity();void readRemoteAccess();timer=setInterval(()=>{run(worker.snapshot,true);void readAgreementRuntime()},5000);});
let accessTimer;onMounted(()=>{if(!nativeDesktop&&!browserPreview)accessTimer=setInterval(readRemoteAccess,30000);});
onUnmounted(()=>{clearInterval(timer);clearInterval(accessTimer);clearTimeout(leaseTimer);});
</script>
<template>
<a class="skip-link" href="#worker-content">Skip to worker content</a>
<div class="worker-shell">
<aside class="worker-sidebar">
 <div class="brand-lockup"><img :src="brand" class="brand-logo" alt="" width="36" height="36"><span class="brand">MicroRunner-Linux<small :title="`Build ${appVersion}`">WORKER CONSOLE</small></span></div>
 <nav class="worker-nav" aria-label="Worker sections">
  <div v-for="group in navGroups" :key="group.label" class="nav-group">
   <p class="nav-group-label">{{group.label}}</p>
   <button v-for="entry in group.items" :key="entry" type="button" :aria-label="menuLabel[entry]??entry" :aria-current="entry===tab?'page':undefined" aria-controls="worker-content" @click="switchTab(entry)"><svg class="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path :d="navIcons[tabs.indexOf(entry)]" /></svg><span>{{menuLabel[entry]??entry}}</span><span v-if="entry==='Services & agreement'&&services?.dirty" class="nav-dot" aria-label="Unsaved changes"></span></button>
  </div>
 </nav>
 <div class="sidebar-footer"><span class="connection-dot" :class="{connected:linked||snap?.kamaji_checkin?.state==='checking'}"></span><div><strong>{{previewCheckin?.label ?? (linked?'Kamaji connected':'Not connected')}}</strong><small>Local worker workspace</small></div></div>
</aside>
<div class="workspace">
 <header class="workspace-header" :class="{'has-native-close':nativeDesktop}">
  <div class="pane-title"><h1 id="worker-section-title">{{paneMeta[tab][0]}}</h1><p>{{paneMeta[tab][1]}}</p></div>
  <div class="pane-header-tools">
   <HeaderAction v-if="tab==='Overview'" label="Refresh worker" :disabled="busy" @click="run(worker.refresh)"/>
   <HeaderAction v-if="tab==='Pairing'&&linked&&!nativeDesktop" label="Check connection" :disabled="busy||snap?.pairing?.busy" @click="run(worker.refresh)"/>
   <HeaderAction v-if="tab==='Services & agreement'" label="Refresh services" :disabled="!canRefreshServices" @click="refreshAgreements"/>
   <HeaderAction v-if="tab==='Jobs & history'&&(cap('jobs')||jobRows.length)" label="Refresh job history" :disabled="busy" @click="run(worker.refreshJobHistory)"/>
   <HeaderAction v-if="tab==='Health & diagnostics'" label="Refresh health" :disabled="busy" @click="run(worker.refresh)"/>
   <HeaderAction v-if="tab==='Runtime'" label="Refresh runtime status" :disabled="!runtimePanel||runtimePanel.busy" @click="runtimePanel.refresh()"/>
   <template v-if="tab==='Tunnels'">

    <HeaderAction v-if="networkView==='Connection'" label="Check registration" :disabled="!allow('tunnel_status')" @click="run(worker.refreshTunnel)"/>
    <HeaderAction v-else label="Refresh tunnel profiles" :disabled="draftBusy||busy" @click="refreshDrafts();run(worker.refresh)"/>
   </template>
   <div class="sync-state" role="status"><span class="connection-dot" :class="{connected:!!snap&&!snapshotStale}"></span>{{busy?'Working…':refreshing?'Syncing…':snapshotStale?'No fresh update; last '+updatedLabel:snap?'Updated '+updatedLabel:'Waiting for worker'}}</div>
  </div>
  <button v-if="nativeDesktop" class="secondary pane-icon-action workspace-close" type="button" aria-label="Close" title="Return to Debian text console" @click="openCloseDialog"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg></button>
 </header>
 <dialog v-if="nativeDesktop" ref="closeDialog" class="worker-close-dialog" aria-labelledby="worker-close-title" aria-describedby="worker-close-description">
  <form method="dialog" @submit.prevent="confirmClose">
   <h2 id="worker-close-title">Close the Worker UI?</h2>
   <p id="worker-close-description">This closes the window and returns you to the Debian text console. It does not stop the Worker.</p>
   <p>To reopen it, run:</p>
   <code class="reopen-command">mr-worker shell</code>
   <div class="actions">
    <button type="button" class="secondary" autofocus @click="closeDialog?.close()">Cancel</button>
    <button type="submit">Close UI</button>
   </div>
  </form>
 </dialog>
<p v-if="browserPreview" class="note" role="status">Local UI preview · recorded diagnostics · no Kamaji connection</p>
<main :class="{'job-history-workspace':tab==='Jobs & history','agreement-workspace':tab==='Services & agreement','performance-workspace':tab==='Service Performance','tunnel-workspace':tab==='Tunnels'&&networkView==='Saved profiles'}" id="worker-content" tabindex="-1" aria-labelledby="worker-section-title" :aria-busy="busy">

<section v-if="tab==='Overview'" class="overview-panel">
 <div class="metric-grid">
  <article class="metric-card"><span class="metric-label">KAMAJI CONNECTION</span><strong :class="{ 'positive-text':linked || snap?.kamaji_checkin?.state==='checking' }">{{snap?connectionStatus:'Awaiting data'}}</strong><p>{{previewCheckin?.detail ?? value(snap?.pairing?.status,'Waiting for the desktop worker')}}</p></article>
  <article class="metric-card"><span class="metric-label">HOSTING AGREEMENTS</span><strong>{{snap&&services?.known!==false?agreedCount:'\u2014'}} <small>confirmed</small></strong><p>{{services?.known===false?'No confirmed agreement inventory':selectedCount+' selected locally · '+serviceRows.length+' available'}}</p></article>
  <article class="metric-card"><span class="metric-label">TUNNEL CONNECTIONS</span><strong>{{snap&&snap.network?.known!==false?activeConnections:'\u2014'}} <small>active</small></strong><p>Connection state; public routes require verification.</p></article>
 </div>
 <article class="next-step"><div class="next-step-icon" aria-hidden="true">&#8599;</div><div><p class="eyebrow">NEXT STEP</p><h3>{{nextStep.title}}</h3><p>{{nextStep.detail}}</p></div><button type="button" @click="switchTab(nextStep.tab)">{{nextStep.action}} <span aria-hidden="true">&#8594;</span></button></article>
 <div class="overview-grid"><article class="surface"><div class="surface-heading"><h3>Worker identity</h3><span class="pill">Local device</span></div><div class="row"><strong>Worker ID</strong><code>{{workerId ?? (snap?.kamaji_checkin?.state==='checking'?'Not available':'Not linked')}}</code></div><div class="row"><strong>Last verified check-in</strong><span>{{checkinLabel}}</span></div><div class="row"><strong>Lease expiry</strong><span>{{leaseExpiry}}</span></div><div class="actions"><button class="secondary" type="button" @click="switchTab('Pairing')">Manage connection &#8594;</button></div></article>
 <article class="surface"><div class="surface-heading"><h3>Route evidence</h3><span class="pill">Reported status</span></div><p class="route-evidence">{{value(snap?.network?.status,'No verified route information yet.')}}</p><p class="note">An active connector alone does not confirm customer reachability.</p><p v-if="snap?.network?.tailscale?.error_phase" class="note" role="status">{{snap.network.tailscale.status}}</p><div class="actions"><button class="secondary" type="button" @click="switchTab('Tunnels')">Inspect tunnels &#8594;</button></div></article></div>
</section>
<section v-if="tab==='Pairing'" class="content-sized">
 <KamajiLocalEnrollment v-if="nativeDesktop" :checking="snap?.kamaji_checkin?.state==='checking'" :last-check-in="checkinLabel" @connected="enrollmentConfirmed" @lease-checked="readLeaseNotice" @edit-profile="switchTab('Settings')" />
 <template v-else>
  <div class="row"><strong>Connection</strong><span role="status">{{connectionStatus}}</span></div>
  <div class="row"><strong>Last verified check-in</strong><span>{{checkinLabel}}</span></div>
 </template>
  <div v-if="remoteAdmin && workerId" class="actions">
  <button class="secondary" type="button" :disabled="reconnectBusy" @click="reconnectDialog?.showModal()">Reconnect existing Worker</button>
  <button v-if="reconnectPending" class="secondary" type="button" :disabled="reconnectBusy" @click="remoteReconnect(true)">Check Kamaji approval</button>
 </div>
 <p v-if="remoteAdmin&&reconnectNote" class="note" role="status">{{reconnectNote}}</p>
 <dialog v-if="remoteAdmin && workerId" ref="reconnectDialog" aria-labelledby="worker-reconnect-title">
  <h3 id="worker-reconnect-title">Reconnect this Worker</h3>
  <p class="note">Confirm the already registered operator email. This is not a second profile. Kamaji checks this device's signature; a new Worker identity will not be created.</p>
  <form class="fields" @submit.prevent="remoteReconnect()"><label><span>Registered operator email</span><input type="email" v-model="reconnectEmail" maxlength="254" required></label>
   <div class="actions"><button type="button" class="secondary" @click="reconnectEmail='';reconnectDialog.close()">Cancel</button><button type="submit" :disabled="reconnectBusy">Reconnect</button></div></form>
 </dialog>
 <EnrollmentLease v-if="remoteAdmin && workerId" @checked="readLeaseNotice" />
 <section v-if="!nativeDesktop && !remoteAdmin && workerId" class="lease-settings" aria-label="Enrollment lease">
  <div class="surface-heading"><h3>Enrollment lease</h3><button type="button" class="secondary" :disabled="busy" @click="run(worker.snapshot)">Check lease</button></div>
  <p class="note">Kamaji sets the expiry. The existing authorization is preserved.</p>
  <div class="row"><strong>Expires</strong><span>{{leaseExpiry}}</span></div>
  <p class="note">Remote lease changes require an approved management device; the current HTTPS viewer is read-only.</p>
 </section>
 <p v-if="!nativeDesktop && !linked && snap?.pairing?.pending" class="note">Kamaji is waiting for Admin approval. Leave the app open to check automatically.</p>
 <template v-else-if="!nativeDesktop && !linked && cap('pairing')">
  <p class="lead">Enter the device admin’s details. We’ll send a verification code to their email before Kamaji reviews the request.</p>
  <form v-if="!showConnectionCode" class="fields" @submit.prevent="sendConnection()">
   <div class="row"><strong>Worker</strong><span>{{operatorProfile?.worker_name||'Profile not complete'}}</span></div>
   <div class="row"><strong>Operator</strong><span>{{operatorProfile?.operator_name||'Not set'}} · {{operatorProfile?.email||'Email not set'}}</span></div>
   <button class="secondary" type="button" @click="switchTab('Settings')">Edit Worker Profile in Settings</button>
   <details class="initial-lease"><summary>Request an enrollment lease (optional)</summary>
    <label class="choice"><input type="checkbox" v-model="initialLease"> Include a lease request</label>
    <template v-if="initialLease">
     <p class="note">Kamaji asks an admin to approve your requested duration. This does not grant an enrollment or extend an existing lease.</p>
     <div class="initial-lease-fields">
      <label><span>Requested duration</span><input v-model.number="initialAmount" type="number" min="1" :max="initialMax" required></label>
      <label><span>Requested unit</span><select v-model="initialUnit" @change="initialAmount=1"><option value="months">Months</option><option value="years">Years</option></select></label>
      <label><span>Requested action on expiry</span><select v-model="initialOnExpiry"><option value="notify_and_relink">Notify and require re-link</option><option value="relink">Require re-link only</option></select></label>
     </div>
    </template>
   </details>
   <div class="actions"><button :disabled="!allow('pairing')||snap?.pairing?.busy||!profileReady">Send verification code</button>
    <button class="secondary" type="button" @click="showConnectionCode=true">I already have a code</button></div>
  </form>
  <form v-else class="fields" @submit.prevent="sendPair">
   <label><span>One-time code</span><input v-model="code" maxlength="128" type="text" spellcheck="false" autocapitalize="none" autocomplete="one-time-code" required></label>
   <div class="actions"><button :disabled="!allow('pairing')||snap?.pairing?.busy">Verify code</button>
    <button class="secondary" type="button" @click="showConnectionCode=false">Back to contact details</button></div>
  </form>
  <details><summary>Other ways to connect</summary><p>For an Admin helping you directly. This legacy option does not verify the operator email.</p>
   <button type="button" :disabled="!allow('pairing')||snap?.pairing?.busy" @click="run(worker.requestAutoEnrollment)">Request Admin enrollment</button>
  </details>
 </template>
 <div v-if="!nativeDesktop && snap?.pairing?.pending && snap?.pairing?.approval_code" class="row"><div><strong>Kamaji approval code</strong><small class="item-sub">Use this code for the same Worker ID in your Kamaji admin panel.</small></div><code>{{snap.pairing.approval_code}}</code></div>
</section>
<section v-if="tab==='Services & agreement'" class="agreements-panel">
 <dialog ref="agreementDialog" class="dialog" aria-labelledby="agreement-confirm-title">
  <h3 id="agreement-confirm-title">Save hosting agreements?</h3>
  <p class="note">Kamaji will verify the current enrollment, qualification and agreement revision. Only the selected changes are submitted.</p>
  <div class="actions"><button type="button" class="secondary" @click="agreementDialog.close()">Cancel</button><button type="button" :disabled="!canEditAgreement||!services?.dirty" @click="saveManagedAgreement">Confirm save</button></div>
 </dialog>
 <div class="agreement-grid">
  <GridToolbar v-if="serviceRows.length" label="Filter services">
   <label class="search-field"><span>Search service</span><input v-model="serviceSearch" type="search" maxlength="100" placeholder="Name or service ID"></label>
   <label><span>Eligibility</span><select v-model="eligibilityFilter"><option value="all">All eligibility</option><option value="eligible">Eligible</option><option value="non-eligible">Unavailable</option></select></label>
   <label><span>Agreement</span><select v-model="agreementFilter"><option value="all">All agreements</option><option value="opted">Selected locally</option><option value="non-opted">Not selected</option><option value="agreed">Confirmed by Kamaji</option></select></label>
   <template v-if="agreementFiltersActive" #actions><button class="secondary" type="button" @click="clearAgreementFilters">Clear</button></template>
  </GridToolbar>
  <StandardGrid label="Service agreements">
   <table class="standard-grid-table">
    <thead><tr><th scope="col" :aria-sort="serviceSort==='asc'?'ascending':'descending'"><button type="button" @click="serviceSort=serviceSort==='asc'?'desc':'asc'">Service <span aria-hidden="true">{{serviceSort==='asc'?'↑':'↓'}}</span></button></th><th scope="col" class="selection-cell">Hosting</th></tr></thead>
    <tbody>
     <tr v-for="row in filteredServices" :key="row.id" :class="{'service-attributes-invalid':row.attribute_errors?.length||attributePickerErrors[row.id]}">
      <td>
       <div class="cell-detail"><strong class="record-title">{{row.label ?? row.id}}</strong><span class="pill" :class="{good:row.eligible===true}">{{row.eligible===true?'Eligible':row.eligible===false?'Unavailable':'Not verified'}}</span><span v-if="row.agreed" class="note">Agreed</span><span v-if="!!row.enabled!==!!row.agreed" class="note">Pending change</span></div>
       <small class="item-sub">{{value(row.reason,'No qualification evidence provided')}}<template v-if="debianMemory(row).minimum!=null"> · {{debianMemory(row).minimum}} MiB minimum</template></small>
       <button type="button" class="secondary cell-action record-details-button" :aria-label="'Details for '+(row.label??row.id)" @click="openServiceDetail(row,$event)">Details</button>
       <p v-if="attributePickerErrors[row.id]||row.attribute_errors?.length" class="service-attribute-issue" role="alert">Service attributes require attention.</p>
      </td>
      <td class="selection-cell"><label :title="row.adjustable?'Select '+(row.label??row.id)+' for hosting':'Hosting change unavailable; check service details'"><input type="checkbox" :checked="row.enabled" :aria-label="'Select '+(row.label??row.id)+' for hosting'" :disabled="managementAccess?(!canEditAgreement||!row.adjustable):(!allow('services')||!linked||!row.adjustable)" @change="stageAgreement(row,$event)"></label></td>
     </tr>
     <tr v-if="!filteredServices.length"><td colspan="2">{{serviceRows.length?'No matching services. Clear search or change filters.':services?.busy?'Checking agreements…':services?.known?'No services reported.':'Agreement inventory unavailable.'}}</td></tr>
    </tbody>
   </table>
  </StandardGrid>
  <GridFooter label="Agreement actions">
   <span>{{filteredServices.length}} of {{serviceRows.length}} services<template v-if="services?.dirty"> · {{agreementPendingCount}} pending</template></span>
   <template #actions>
    <template v-if="managementAccess">
     <button type="button" class="secondary" aria-label="Discard edits" :disabled="!services?.dirty||services?.busy" @click="discardManagedAgreement">Cancel</button>
     <button type="button" aria-label="Save agreement" :disabled="!canEditAgreement||!services?.dirty" @click="agreementDialog?.showModal()">Save</button>
    </template>
    <template v-else-if="cap('services')">
     <button type="button" class="secondary" aria-label="Discard edits" :disabled="!allow('services')||!services?.dirty||services?.busy" @click="run(worker.discardServiceEdits)">Cancel</button>
     <button type="button" aria-label="Save agreement" :disabled="!allow('services')||!linked||!services?.dirty||services?.busy||!!attributePicker" @click="run(worker.saveServiceAgreement)">Save</button>
    </template>
    <span v-else class="note">Read-only viewer</span>
   </template>
  </GridFooter>
  <p v-if="!agreementsConnected" class="agreement-status">A current Kamaji connection is required. <button type="button" class="secondary" @click="switchTab('Pairing')">Open Connection</button></p>
  <p class="agreement-status" role="status">{{services?.status}}</p>
 </div>
 <Teleport to="body">
  <dialog ref="serviceDetailDialog" class="record-modal" aria-labelledby="agreement-detail-title" @close="closeServiceDetail">
   <header><h3 id="agreement-detail-title">{{serviceDetail?.label??'Service details'}}</h3><button type="button" class="secondary" aria-label="Close service details" @click="serviceDetailDialog.close()">Close</button></header>
   <div v-if="serviceDetail" class="record-modal-body">
    <p class="note">{{value(serviceDetail.reason,'No qualification evidence provided')}}</p>
    <div class="row"><strong>Minimum RAM (Debian Podman)</strong><span>{{debianMemory(serviceDetail).minimum==null?'Not verified':debianMemory(serviceDetail).minimum+' MiB'}}</span></div>
    <div v-if="debianMemory(serviceDetail).peak!=null" class="row"><strong>Last measured peak</strong><span>{{debianMemory(serviceDetail).peak}} MiB</span></div>
    <ServiceLaneDetails v-if="!serviceDetail.eligible" :row="serviceDetail" :runtime="agreementRuntime" :loading="agreementRuntimeLoading"/>
    <section v-if="serviceDetail.required_attributes?.includes('storage_folder')">
     <h3>Storage folder</h3><p class="note">{{servicePaths[serviceDetail.id]||'No folder applied'}}</p>
     <button type="button" class="secondary" :disabled="!!attributePicker||busy||services?.busy" @click="chooseServicePath(serviceDetail.id)">Choose and apply folder</button>
    </section>
    <button v-if="!nativeDesktop && serviceDetail.id==='web-hosting-service-static'" type="button" class="secondary" :disabled="busy||services?.busy||!linked" @click="run(()=>worker.retestStaticService())">Retest service</button>
    <p v-if="attributePickerErrors[serviceDetail.id]" class="service-attribute-issue" role="alert">{{attributePickerErrors[serviceDetail.id]}}</p>
    <p v-for="issue in serviceDetail.attribute_errors??[]" :key="issue" class="service-attribute-issue" role="alert">{{issue}}</p>
   </div>
  </dialog>
 </Teleport>
</section>
<section v-if="tab==='Service Performance'" class="performance-pane"><ServicePerformance :runs="nativeRuns ?? snap?.runs ?? null" :catalog="serviceRows" /></section>
<section v-if="tab==='System Indicators'" class="system-pane"><SystemIndicators :snapshot="snap" /></section>
<section v-if="tab==='Network'" class="network-panel">
 <article class="surface">
  <div class="surface-heading"><h3>Local network</h3><span v-if="browserPreview" class="pill">Sample data · UI review only</span><button v-if="!browserPreview" type="button" class="secondary" :disabled="networkLoading" @click="refreshLocalNetwork">Refresh</button></div>
  <div v-if="shownNetwork?.interfaces.length" class="lan-interfaces" role="list" aria-label="LAN interfaces">
   <div v-for="item in shownNetwork.interfaces" :key="item.name" class="row lan-interface" role="listitem">
    <div class="lan-interface-name"><button type="button" class="secondary pane-icon-action" :aria-label="'Settings for '+item.name" :title="'Settings for '+item.name" @click="networkSettingsDialog?.open(item)"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="m9.1 4.8.6-2h4.6l.6 2 1.8 1 2.1-.4 2.3 4-1.4 1.6v2.1l1.4 1.6-2.3 4-2.1-.4-1.8 1-.6 2H9.7l-.6-2-1.8-1-2.1.4-2.3-4 1.4-1.6V11L2.9 9.4l2.3-4 2.1.4z"/></svg></button>
     <strong>{{item.name}}</strong><span v-if="item.wireless===true" class="note">Wi-Fi</span><span class="pill">{{item.link}}</span>
    </div>
    <code v-if="Array.isArray(item.ipv4) && item.ipv4.length" class="lan-address">{{item.ipv4.join(', ')}}</code>
    <span v-else class="note lan-address">No LAN IPv4 assigned</span>
   </div>
  </div>
  <p v-else class="note">{{networkLoading ? 'Checking LAN interfaces…' : shownNetwork ? 'No LAN interfaces reported.' : 'Network details unavailable.'}}</p>
  <div class="row" :title="shownInternet.detail"><strong>Internet</strong><span class="internet-marker" role="status"><span class="internet-dot" :class="{'internet-dot-online':shownInternet.verified}" aria-hidden="true"></span>{{shownInternet.label}}</span></div>
  <div class="row"><strong>Public IPv4</strong><span>{{browserPreview ? "198.51.100.24 (sample)" : "Not verified by Kamaji"}}</span></div>
  <p class="note">Network settings are preview-only. This build does not change the Worker’s network.</p>
  <NetworkInterfaceDialog ref="networkSettingsDialog"/>
     <section v-if="browserPreview || nativeDesktop" class="surface" aria-labelledby="lan-certificate-heading">
    <div class="surface-heading"><h3 id="lan-certificate-heading">LAN HTTPS certificate</h3><span class="pill">{{browserPreview ? 'Sample · not a real certificate' : 'Not verified'}}</span></div>
    <div class="row"><strong>Worker HTTPS address</strong><code>{{browserPreview ? 'https://192.0.2.16:18799/' : 'Not verified by the local listener'}}</code></div>
    <div class="row"><strong>Certificate expiry</strong><span>{{browserPreview ? 'Example: 90 days' : 'Not verified'}}</span></div>
    <div class="row"><strong>SHA-256 certificate fingerprint</strong><code>{{browserPreview ? 'Sample fingerprint · no certificate' : 'Not verified'}}</code></div>
    <div class="row"><strong>Enrollment code</strong><span>{{browserPreview ? 'Example code only' : 'Not available'}}</span></div>
    <div class="actions"><button type="button" class="secondary" disabled>Generate certificate</button><button type="button" class="secondary" disabled>Regenerate</button><button type="button" class="secondary" disabled>Download public certificate</button><button type="button" class="secondary" disabled>Copy fingerprint</button></div>
    <p class="note">Certificate generation and rotation require a verified local administrator and are not wired in this build. Private keys are never displayed.</p>
   </section>
   <HttpsAdminEnrollment v-if="nativeDesktop" :enrollment="httpsAdminEnrollment" />
   <section v-else-if="browserPreview" class="surface" aria-labelledby="browser-access-preview-heading">
    <div class="surface-heading"><h3 id="browser-access-preview-heading">HTTPS browser access</h3><span class="pill">Preview only</span></div>
    <p class="note">No live browser devices or certificate requests are shown. Enrollment actions are available only in the native Worker.</p>
    <label class="note" for="browser-preview-csr">Public certificate request (PEM)</label>
    <textarea id="browser-preview-csr" rows="3" disabled placeholder="Public certificate request"></textarea>
    <div class="actions"><button type="button" disabled>Review request</button></div>
   </section>
 </article>
</section>
<section v-if="tab==='Tunnels'" class="network-panel">
 <div class="network-tools">
  <div class="network-switcher" role="group" aria-label="Tunnel views">
   <button v-for="view in ['Connection','Saved profiles']" :key="view" type="button" class="secondary" :aria-pressed="networkView===view" @click="switchNetwork(view)">{{view}}</button>
  </div>
 </div>
 <label v-if="networkView==='Connection'" class="provider-setting"><span>Provider</span><select v-model="provider" @change="changeProvider"><option value="tailscale_funnel">Tailscale Funnel</option><option value="cloudflare">Cloudflare Tunnel</option></select></label>
<datalist id="known-channel-services"><option v-for="service in serviceRows" :key="service.id" :value="service.id">{{service.label}}</option></datalist>
 <div v-if="networkView==='Connection'" class="network-view">
  <div class="row"><div><strong>VPS route</strong><small class="item-sub tunnel-status">{{value(snap?.network?.status,'Not verified')}} · Direct HTTPS: {{value(snap?.network?.direct_status,'Not assessed')}}</small></div></div>
 <div v-if="provider==='cloudflare'">
  <div class="row"><strong>Cloudflare connector</strong><span class="pill" :class="{good:snap?.network?.cloudflare?.running}">{{snap?.network?.cloudflare?.running?'Running':'Not running'}}</span></div>
  <p class="note">{{value(snap?.network?.cloudflare?.status,'Not checked')}}</p>
  <p class="note">Open the saved tunnel profile to see its service routes, or Diagnostics for its proof endpoint.</p>
  <p v-if="!cap('cloudflare_connector')" class="note">The verified Cloudflare companion is not available in this worker package.</p>
 </div>
 <div v-else>
  <div class="row"><strong>Embedded Tailscale node</strong><span class="pill" :class="{good:snap?.network?.tailscale?.running}">{{snap?.network?.tailscale?.proof_open?'Proof listening':snap?.network?.tailscale?.running?'Running':'Not running'}}</span></div>
  <p class="note tunnel-status" role="status">{{value(snap?.network?.tailscale?.status,'Not checked')}}</p>
  <p class="note">On app start, a matching saved node can publish only the proof. Stop node pauses it for this app session.</p>
  <div class="actions">
   <button v-if="!profileRows.length" type="button" :disabled="!canEnrollUnbound" @click="confirmProfile('tailscale')">Start device enrollment</button>
   <template v-if="!tsRuntime?.profile_id">
    <button v-if="tsRuntime?.approval_available" type="button" class="secondary" :disabled="!allow('embedded_tailscale')" @click="run(()=>worker.approvalTailscale(null))">Open device approval</button>
    <button v-if="tsRuntime?.publish_available" type="button" :disabled="!allow('embedded_tailscale')" @click="confirmProfile('publish')">Publish proof</button>
    <button v-if="tsRuntime?.running||tsRuntime?.startup_pending" type="button" class="secondary" :disabled="!allow('embedded_tailscale')" @click="run(()=>worker.stopTailscale(null))">Stop node</button>
   </template>
  </div>
  <p v-if="!cap('embedded_tailscale')" class="note">The verified Tailscale companion is not available in this worker package.</p>
 </div>
 </div>
 <div v-else class="network-view tunnel-grid-view">
  <GridToolbar label="Filter tunnel profiles">
   <label class="search-field"><span>Search profiles</span><input v-model="profileSearch" type="search" placeholder="Name, endpoint or status"></label>
   <label><span>Provider</span><select v-model="provider" @change="changeProvider"><option value="tailscale_funnel">Tailscale Funnel</option><option value="cloudflare">Cloudflare Tunnel</option></select></label>
   <template #actions><button type="button" :disabled="!canNewProfile" @click="editProfile(null,$event)">New profile</button></template>
  </GridToolbar>
  <StandardGrid label="Saved tunnel profiles">
   <table class="standard-grid-table tunnel-table">
    <thead><tr><th scope="col" :aria-sort="profileSort==='asc'?'ascending':'descending'"><button type="button" @click="profileSort=profileSort==='asc'?'desc':'asc'">Profile {{profileSort==='asc'?'↑':'↓'}}</button></th><th scope="col" class="tunnel-action-column">Actions</th></tr></thead>
    <tbody>
     <tr v-if="!filteredProfiles.length"><td colspan="2">{{profileRows.length?'No matching profiles.':'No saved profiles reported for this provider.'}}</td></tr>
     <tr v-for="row in filteredProfiles" :key="row.id" :aria-label="row.description+' tunnel profile'">
      <td>
       <strong class="record-title">{{cfGroup?.id===row.id && row.description.toLowerCase()==='cloudflare worker proof'?'MicroRunner Cloudflare tunnel':row.description}}</strong>
       <small class="item-sub">{{row.endpoint}}</small>
       <span class="pill" :class="{good:ownActive(row)}">{{rowState(row)}}</span>
       <small v-if="ownRuntime(row)?.status" class="item-sub">{{ownRuntime(row).status}}</small>
       <small v-if="cfGroup?.id===row.id&&ownActive(row)&&snap?.network?.managed_call_runtime==='private_running'" class="item-sub">Call runtime active in private mode.</small>
      </td>
      <td><div class="tunnel-row-actions">
       <button type="button" class="secondary" @click="openChannels(row,$event)" :aria-label="'Channels for '+row.description">Channels ({{channelsFor(row).length}})</button>
       <button class="secondary" :disabled="!canEditProfile(row)" type="button" @click="editProfile(row,$event)">Edit</button>
       <button v-if="!row.draft&&!ownActive(row)" type="button" :disabled="!canConnect(row)" @click="confirmProfile(row.provider==='cloudflare'?'cloudflare':'tailscale',row.id)">Connect</button>
       <button v-if="!row.draft&&!ownActive(row)&&row.provider==='tailscale_funnel'" type="button" :disabled="!canConnect(row)" title="Connect and publish only the isolated public proof once the node is approved" @click="run(()=>worker.startTailscale(row.id,true))">Connect &amp; publish proof</button>
       <template v-if="ownActive(row)&&row.provider==='tailscale_funnel'">
        <button v-if="tsRuntime?.approval_available" type="button" class="secondary" :disabled="!allow('embedded_tailscale')" @click="run(()=>worker.approvalTailscale(row.id))">Approve device</button>
        <button v-if="tsRuntime?.publish_available" type="button" class="secondary" :disabled="!allow('embedded_tailscale')" @click="confirmProfile('publish',row.id)">Publish proof</button>
       </template>
       <button v-if="ownActive(row)" class="secondary" type="button" :disabled="busy" @click="run(()=>row.provider==='cloudflare'?worker.stopCloudflare(row.id):worker.stopTailscale(row.id))">Stop</button>
       <button v-if="cfGroup?.id===row.id" type="button" class="secondary" @click="switchTab('Health & diagnostics')">Diagnostics</button>
       <button class="secondary danger" :disabled="!canEditProfile(row)||(!row.draft&&(providerTransition||lifecycleConfirm))" type="button" @click="requestRemoveProfile(row,$event)">Remove</button>
      </div></td>
     </tr>
    </tbody>
   </table>
  </StandardGrid>
  <GridFooter label="Tunnel profile status">{{filteredProfiles.length}} of {{profileRows.length}} profiles <template v-if="!cap('tunnel_profiles')&&!canDraft">· Management unavailable</template><template v-if="profileOutcome"> · {{profileOutcome}}</template></GridFooter>
 <ChannelEditor ref="channelEditor"
  :profile="selectedChannelProfile"
  :rows="selectedChannelProfile?channelsFor(selectedChannelProfile):[]"
  :lock="channelLock"
  :facts="selectedChannelProfile?channel=>routeFacts(selectedChannelProfile,channel):undefined"
  :revision="selectedChannelProfile?.draft?draftRegistry?.revision:undefined" :persist="(items,expected)=>persistChannels(selectedChannelProfile,items,expected)" />
 <div v-if="provider==='tailscale_funnel'&&tsRuntime?.error_phase&&!tsRuntime?.profile_id" class="note" role="status">{{tsRuntime.status}}</div>
 </div>
 <Teleport to="body">
  <dialog ref="profileDialog" class="record-modal" aria-labelledby="profile-form-title" @close="closedProfile" @cancel="draftBusy&&$event.preventDefault()">
   <header><h3 id="profile-form-title">{{profileId?'Edit profile':'New profile'}}</h3><button type="button" class="secondary" :disabled="draftBusy" @click="profileDialog.close()">Close</button></header>
   <div class="record-modal-body">
    <form id="tunnel-profile-form" class="modal-form" @submit.prevent="saveProfile">
     <label><span>Profile name</span><input v-model="description" maxlength="64" required></label>
     <label><span>Public HTTPS endpoint</span><input v-model="endpoint" type="url" maxlength="256" placeholder="https://mr-worker.yourdomain.com" required></label>
     <label v-if="cloudflareSetup"><span>Tunnel token or setup command</span><input v-model="providerEntry" type="password" maxlength="4200" autocomplete="off" spellcheck="false" autocapitalize="off" :required="!profileId&&!draftMode"><small class="note">{{profileId?'Leave blank to keep the saved token.':'Paste the token or copied cloudflared setup command; it is never executed.'}}</small></label>
     <p v-if="cloudflareSetup" class="note">Use only the dedicated Worker endpoint as the origin, never an admin panel or unrelated service.</p>
     <p v-if="draftMode" class="note">Saved as a protected draft. It will not connect or publish routes.</p><p v-if="profileOutcome||error" class="note" role="alert">{{profileOutcome||error}}</p>
    </form>
   </div>
   <footer><span class="note">Manage channels after saving the profile.</span><div class="grid-actions"><button type="button" class="secondary" :disabled="draftBusy" @click="profileDialog.close()">Cancel</button><button type="submit" form="tunnel-profile-form" :disabled="draftMode?(!canDraft||draftBusy):!allow('tunnel_profiles')">Save</button></div></footer>
  </dialog>
  <dialog ref="removeProfileDialog" class="record-modal" aria-labelledby="remove-profile-title" @close="closedRemoveProfile" @cancel="draftBusy&&$event.preventDefault()">
   <header><h3 id="remove-profile-title">Remove local tunnel profile?</h3></header>
   <div class="record-modal-body"><p>Remove <strong>{{removeCandidate?.description}}</strong> from this device? This cannot be undone.</p><p v-if="profileOutcome" role="alert">{{profileOutcome}}</p></div>
   <footer><span class="note">Only this profile is affected.</span><div class="grid-actions"><button type="button" class="secondary" :disabled="draftBusy" @click="removeProfileDialog.close()">Cancel</button><button type="button" class="danger" :disabled="!canEditProfile(removeCandidate)||(!removeCandidate?.draft&&(providerTransition||lifecycleConfirm))" @click="removeProfile">Remove</button></div></footer>
  </dialog>
 </Teleport>
 <Teleport to="body">
  <dialog ref="lifecycleDialog" class="worker-modal" aria-labelledby="tunnel-confirm-title" aria-describedby="tunnel-confirm-detail" @close="clearLifecycle">
   <h3 id="tunnel-confirm-title">{{lifecycleConfirm==='publish'?'Publish tunnel proof?':'Connect tunnel?'}}</h3>
   <p v-if="confirmLabel"><strong>{{confirmLabel}}</strong></p>
   <p id="tunnel-confirm-detail">{{confirmations[lifecycleConfirm]}}</p>
   <div class="actions"><button type="button" class="secondary" autofocus @click="closeLifecycle">Cancel</button><button type="button" :disabled="busy" @click="confirmLifecycle">Continue</button></div>
  </dialog>
 </Teleport>
</section>
<section v-if="tab==='Jobs & history'" class="jobs-panel">
 <div v-if="cap('jobs')" class="job-toolbar" role="group" aria-label="Job controls">
  <button type="button" :disabled="!allow('jobs')||snap?.jobs?.busy" @click="run(()=>worker.startJob('local_self_test'))">Local self-test</button>
  <button type="button" :disabled="!allow('jobs')||!snap?.pairing?.linked||snap?.jobs?.busy" @click="run(()=>worker.startJob('kamaji_pilot'))">Start Kamaji pilot</button>
  <button type="button" class="secondary" :disabled="!allow('jobs')||!snap?.jobs?.stoppable" @click="run(worker.pauseJobs)">Pause new jobs</button>
  <div class="job-private-tools" role="group" aria-label="Private pilot jobs">
   <button type="button" class="secondary" title="Private standalone test fixtures for PNG, CSV and RGB" :disabled="!allow('jobs')||!linked||snap?.jobs?.busy" @click="run(()=>worker.startJob('private_jobs'))">Private fixtures</button>
   <button type="button" class="secondary" title="Private Kamaji test grant required; text only" :disabled="!allow('jobs')||!linked||snap?.jobs?.busy" @click="run(()=>worker.startJob('private_chat'))">Text chat pilot</button>
  </div>
 </div>
 <GridToolbar label="Filter job history"><label class="search-field"><span>Filter jobs</span><input v-model="filter" type="search" placeholder="Job ID, service or status"></label><label><span>Status</span><select v-model="jobStatus"><option value="all">All statuses</option><option v-for="state in jobStatuses" :key="state">{{state}}</option></select></label><label><span>Runtime</span><select v-model="jobRuntime"><option value="all">All runtimes</option><option v-for="runtime in jobRuntimes" :key="runtime">{{runtime}}</option></select></label><template #actions><button v-if="filter||jobStatus!=='all'||jobRuntime!=='all'" type="button" class="secondary" @click="filter='';jobStatus='all';jobRuntime='all'">Clear</button></template></GridToolbar>
 <StandardGrid class="job-log-grid" label="Scrollable job history">
  <table class="standard-grid-table job-log-table" aria-label="Job history events">
   <thead><tr><th scope="col" :aria-sort="jobSort==='asc'?'ascending':'descending'"><button type="button" @click="jobSort=jobSort==='asc'?'desc':'asc'">Time (UTC) {{jobSort==='asc'?'↑':'↓'}}</button></th><th scope="col">Service</th><th scope="col">Status</th><th scope="col">Job / site ID</th></tr></thead>
   <tbody>
    <tr v-for="(entry,index) in jobRows" :key="index" class="job-log-row"><td><time v-if="entry.time" :datetime="entry.time">{{entry.time.replace('T',' ').slice(0,-1)}}</time><template v-else>—</template></td><td>{{entry.service||'—'}}</td><td>{{entry.status}}</td><td><button class="secondary record-details-button" type="button" :aria-label="'Details for job '+(entry.id||entry.status)" @click="openJobDetails(entry,$event)">{{entry.id?entry.id.slice(0,8)+'…':'Details'}}</button></td></tr>
    <tr v-if="!jobRows.length"><td colspan="4">{{snap?.jobs?.known||cap('jobs')||filter?'No reported jobs match this filter.':'Live job history is not available in this build.'}}</td></tr>
   </tbody>
  </table>
 </StandardGrid>
 <GridFooter label="Job history status">{{jobRows.length}} of {{allJobRows.length}} records · {{snap?.jobs?.status??'History may be unavailable'}}</GridFooter>
 <Teleport to="body"><dialog ref="jobDialog" class="record-modal" aria-labelledby="job-detail-title" @close="closedJobDetails"><header><h3 id="job-detail-title">Job details</h3><button type="button" class="secondary" @click="jobDialog.close()">Close</button></header><div v-if="jobDetail" class="record-modal-body"><dl class="job-details"><div><dt>Job ID</dt><dd>{{jobDetail.id||'Not recorded'}}</dd></div><div><dt>Service</dt><dd>{{jobDetail.service||'Not recorded'}}</dd></div><div><dt>Status</dt><dd>{{jobDetail.status}}</dd></div><div><dt>Source</dt><dd>{{jobDetail.source}}</dd></div><div><dt>Runtime</dt><dd>{{jobDetail.runtime||'Not recorded'}}</dd></div><div><dt>Queued / assigned</dt><dd>{{jobDetail.queued||'Not recorded'}} / {{jobDetail.assigned||'Not recorded'}}</dd></div><div><dt>Claimed / finished</dt><dd>{{jobDetail.claimed||'Not recorded'}} / {{jobDetail.finished||'Not recorded'}}</dd></div><div><dt>Result evidence</dt><dd>{{jobDetail.verified===true?'Verified by Kamaji':'Not verified here'}}</dd></div></dl></div><footer><span class="note">Read-only job history</span><button type="button" class="secondary" @click="jobDialog.close()">Done</button></footer></dialog></Teleport>
</section>
<section v-if="tab==='Health & diagnostics'" class="diagnostics-pane">
 <div class="diagnostics-grid">
  <article class="monitor-tile"><h2>Local resources</h2><p>{{value(snap?.health?.local)}}</p></article>
  <article class="monitor-tile"><h2>Kamaji</h2><p>{{connectionStatus}}</p><p class="note">Last verified check-in: {{checkinLabel}}</p></article>
  <dl class="diagnostic-counters">
   <div class="monitor-tile"><dt>Uptime</dt><dd>{{snap?.health?.uptime_seconds==null?'Not measured':snap.health.uptime_seconds+' s'}}</dd></div>
   <div class="monitor-tile"><dt>Accepted jobs</dt><dd>{{value(snap?.health?.accepted_jobs)}}</dd></div>
   <div class="monitor-tile"><dt>Errors</dt><dd>{{value(snap?.health?.errors)}}</dd></div>
  </dl>
  <article class="monitor-tile proof-tile">
   <h2>Cloudflare proof endpoint</h2>
   <template v-if="cfGroup">
    <p>{{cfGroup.endpoint}}/microrunner-cloudflare-proof</p>
    <p class="note">{{groupRuntime?.status??'Connector not running. Public reachability is not verified.'}}</p>
    <p class="note">{{snap?.network?.streaming_reported?'Kamaji acknowledged the last route-health report.':'No route-health acknowledgement yet.'}}</p>
   </template>
   <p v-else class="note">No Cloudflare proof endpoint configured.</p>
  </article>
 </div>
 <PrivateTestPreferences v-if="managementAccess"/>
</section>
<section v-if="tab==='Runtime'"><ServiceRuntime ref="runtimePanel" :qualification="snap?.qualification" :linked="linked" :management-access="managementAccess" @preferences-updated="run(worker.snapshot,true)" @open-vm-settings="switchTab('Settings');switchSettings('vm')"/></section>
<section v-if="tab==='Settings'" class="settings-pane">
 <div class="actions" role="tablist" aria-label="Settings sections">
  <button v-for="item in settingsTabs" :key="item.id" :id="'settings-tab-'+item.id" type="button" class="secondary" role="tab" :aria-selected="settingsPanel===item.id" :aria-controls="'settings-panel-'+item.id" :tabindex="settingsPanel===item.id?0:-1" @click="switchSettings(item.id)" @keydown="settingsTabKey($event,item.id)">{{item.label}}</button>
 </div>
 <div v-show="settingsPanel==='profile'" id="settings-panel-profile" role="tabpanel" aria-labelledby="settings-tab-profile" tabindex="0">
  <WorkerSettings :snapshot="()=>worker.settings({action:'snapshot'})" :execute="worker.settings" :channel-export="settingsTunnels" @opened="applySettingsChannels"/>
 </div>
 <div v-show="settingsPanel==='system'" id="settings-panel-system" role="tabpanel" aria-labelledby="settings-tab-system" tabindex="0">
  <DebianSystemSettings v-if="!browserPreview && settingsPanel==='system'" :snapshot="worker.systemSettings" :show-podman-setup="nativeDesktop"/>
  <p v-if="browserPreview" class="note">Open the Worker to view Debian system settings.</p>
 </div>
 <div v-if="settingsPanel==='vm'" id="settings-panel-vm" role="tabpanel" aria-labelledby="settings-tab-vm" tabindex="0"><VmSettings ref="vmSettings" :management-access="managementAccess"/></div>
</section>
<section v-if="tab==='About'" class="content-sized">
 <div class="row"><strong>Product</strong><span>MicroRunner-Linux</span></div>
 <div class="row"><strong>Build</strong><span>{{appVersion}}<template v-if="buildId"> &middot; {{buildId}}</template></span></div>
</section>
</main>
 <div v-if="leaseNotice" class="error-banner" role="alert"><div><strong>Enrollment lease expired</strong><p>Re-link this worker before it can accept new work.</p></div><button type="button" class="secondary" @click="switchTab('Pairing')">Pairing</button><button type="button" class="secondary" aria-label="Dismiss lease notice" @click="dismissLeaseNotice">×</button></div>
 <div v-if="error" class="error-banner" role="alert"><div><strong>Action needs attention</strong><p>{{error}}</p></div><button type="button" class="secondary" @click="switchTab('Health & diagnostics')">Diagnostics</button><button type="button" class="secondary" aria-label="Dismiss error" @click="error=''">Dismiss</button></div>
</div>
</div></template>

<style scoped>
.lan-interface { gap:.5rem; }
.lan-interface-name { display:flex; align-items:center; flex-wrap:wrap; gap:.4rem; min-width:0; }
.lan-interface-name strong { overflow-wrap:anywhere; }
.lan-address { text-align:right; overflow-wrap:anywhere; }
</style>

<style scoped>
.workspace-header.has-native-close{position:relative;padding-inline-end:50px}
.workspace-close{position:absolute;inset-inline-end:12px;top:9px;display:grid;place-items:center;width:29px;min-height:29px;padding:4px}
</style>

<style scoped>
.worker-close-dialog{width:min(27rem,calc(100% - 2rem));max-height:calc(100% - 2rem);overflow:auto;padding:1rem;border:1px solid var(--line,#a5a8ae);border-radius:.55rem;background:var(--surface,Canvas);color:inherit}
.worker-close-dialog::backdrop{background:rgba(18,24,29,.55)}
.worker-close-dialog h2{margin:0 0 .5rem;font-size:1rem}
.worker-close-dialog .actions{justify-content:flex-end;margin-top:.8rem}
.reopen-command{display:block;padding:.45rem .55rem;border:1px solid var(--line,#a5a8ae);border-radius:.25rem;user-select:all}
</style>

<style scoped>
.internet-marker{display:inline-flex;align-items:center;gap:.4rem}
.internet-dot{display:inline-block;width:.5rem;height:.5rem;border-radius:50%;background:#858a91}
.internet-dot-online{background:#168653}
</style>
