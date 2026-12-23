<script setup>
import {computed,onBeforeUnmount,onMounted,ref} from 'vue';
import {adminSupportCommand,nativeDesktop} from './linux-bridge.js';
import GridToolbar from './GridToolbar.vue';
import StandardGrid from './StandardGrid.vue';
import GridFooter from './GridFooter.vue';
const view=ref(null),busy=ref(false),notice=ref(''),search=ref(''),filter=ref('all'),dialog=ref(null);
const phase=ref('confirm'),role=ref('viewer'),matrix=ref([]),active=ref(null),fingerprint=ref(null);
let timer,disposed=false,opener=null;
const roles={viewer:'read-only browser',admin:'paired Admin browser',ssh:'dedicated SSH recovery'};
const chosen=computed(()=>roles[role.value]);
const rows=computed(()=>[...(view.value?.devices??[]).map(x=>({...x,kind:'HTTPS',key:'https:'+x.fingerprint})),
 ...(view.value?.ssh?.devices??[]).map(x=>({...x,role:'ssh',kind:'SSH',key:'ssh:'+x.id}))]
 .filter(x=>(filter.value==='all'||x.role===filter.value)&&(!search.value.trim()||[x.fingerprint,x.kind,x.role,x.state].join(' ').toLowerCase().includes(search.value.trim().toLowerCase()))));
const total=computed(()=>(view.value?.devices?.length??0)+(view.value?.ssh?.devices?.length??0));
const path=computed(()=>matrix.value.map((row,y)=>{let parts=[];for(let x=0;x<row.length;){if(row[x]==='0'){x++;continue;}let end=x+1;while(row[end]==='1')end++;parts.push('M'+x+' '+y+'h'+(end-x)+'v1h-'+(end-x)+'z');x=end;}return parts.join('');}).join(''));
const fmt=n=>Number.isSafeInteger(n)&&n>0?new Date(n*1000).toLocaleString():'Not verified';
const shownAddress=computed(()=>view.value?.address??'Not verified');
function accept(value){
 if(value?.state!=='ready'||!['viewer','admin','local'].includes(value.role)||typeof value.address!=='string'||!/^https:\/\/\d{1,3}(?:\.\d{1,3}){3}:18799\/$/.test(value.address)||!Array.isArray(value.devices)||!(/^[a-f0-9]{64}$/.test(value.certificate_fingerprint)))throw Error('Protected status unavailable.');
 view.value=value;
 if(phase.value==='qr'&&active.value&&!value.invitation){phase.value='closed';matrix.value=[];active.value=null;notice.value='Invitation closed. Check trusted devices for the result.';}
}
async function refresh(){
 if(busy.value||disposed)return;
 busy.value=true;
 try{const v=await adminSupportCommand({action:'admin-support',mode:'status'});if(!disposed){accept(v);if(!active.value)notice.value='';}}
 catch{if(!disposed){view.value=null;notice.value='Protected Admin Support is unavailable on this build or device.';}}
 finally{busy.value=false;}
}
function open(kind,event){
 if(!nativeDesktop||view.value?.can_pair!==true||busy.value||view.value?.invitation)return;
 role.value=kind;phase.value='confirm';active.value=null;matrix.value=[];notice.value='';opener=event.currentTarget;dialog.value?.showModal();
}
async function create(){
 if(!nativeDesktop||phase.value!=='confirm'||busy.value)return;
 busy.value=true;notice.value='';
 try{
  const res=await adminSupportCommand({action:'admin-support',mode:'pair',role:role.value,confirmed:true});
  const a=res?.invitation,m=res?.qr;
  if(res?.state!=='invitation'||!a||a.role!==role.value||!(/^[a-f0-9]{32}$/.test(a.session))||!Number.isSafeInteger(a.expires)||!Array.isArray(m)||m.length<21||m.length>185||m.some(row=>typeof row!=='string'||row.length!==m.length||!/^[01]+$/.test(row)))throw Error('Invitation unavailable.');
  if(disposed||!dialog.value?.open){await adminSupportCommand({action:'admin-support',mode:'cancel',session:a.session});return;}
  active.value=a;matrix.value=m;phase.value='qr';
 }catch{if(!disposed){phase.value='closed';notice.value='Invitation did not open. Check the protected LAN HTTPS and pairing configuration.';}}
 finally{busy.value=false;}
}
async function cancelInvitation(){
 const a=active.value??view.value?.invitation;
 if(!a||!nativeDesktop)return;
 // Clear visual QR immediately even if the cancellation reply is delayed.
 matrix.value=[];active.value=null;phase.value='closed';
 try{const r=await adminSupportCommand({action:'admin-support',mode:'cancel',session:a.session});
  notice.value=['closed','cancelling'].includes(r?.state)?'Invitation closed or cancellation requested. Check trusted devices for any completed pairing.':'Cancellation could not be confirmed; invitation expires in five minutes.';}
 catch{notice.value='Cancellation unavailable; invitation expires in five minutes.';}
}
function close(){if(busy.value&&phase.value==='confirm')return;void cancelInvitation();dialog.value?.close();}
function closed(){void cancelInvitation();matrix.value=[];const el=opener;opener=null;if(el?.isConnected)el.focus();}
async function copy(){
 try{await navigator.clipboard.writeText(view.value.certificate_fingerprint);notice.value='Fingerprint copied.';}
 catch{fingerprint.value?.focus();fingerprint.value?.select();notice.value='Fingerprint selected. Use Copy.';}
}
function certificate(){
 const pem=view.value?.public_certificate_pem;
 if(typeof pem!=='string'||!pem.startsWith('-----BEGIN CERTIFICATE-----')||pem.includes('PRIVATE KEY')||pem.length>16384)return;
 const url=URL.createObjectURL(new Blob([pem],{type:'application/x-pem-file'}));
 const link=document.createElement('a');link.href=url;link.download='microrunner-worker-public.crt';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
onMounted(()=>{void refresh();timer=setInterval(()=>{if(phase.value==='qr'||view.value?.invitation)void refresh()},4000);});
onBeforeUnmount(()=>{disposed=true;clearInterval(timer);if(active.value)void cancelInvitation();matrix.value=[];});
</script>
<template>
<section class="admin-support" aria-label="Admin Support">
 <header class="support-head"><div><h2>Admin Support</h2><p class="note">Trusted local browser and separate SSH recovery access. Worker identity and Kamaji lease are unchanged.</p></div><button type="button" class="secondary" :disabled="busy" @click="refresh">Refresh</button></header>
 <p v-if="notice" class="note" role="status">{{notice}}</p>
 <div v-if="view" class="support-summary">
  <div class="row"><strong>Configured LAN HTTPS address</strong><code>{{shownAddress}}</code></div>
  <div class="row"><strong>Access role</strong><span>{{view.role==='local'?'Local administrator':view.role==='admin'?'Paired Admin':'Viewer'}}</span></div>
  <div class="row"><strong>Certificate expires</strong><span>{{fmt(view.certificate_expires)}}</span></div>
  <label class="support-fingerprint"><span>Certificate SHA-256 fingerprint</span><input ref="fingerprint" :value="view.certificate_fingerprint" readonly></label>
  <div class="grid-actions"><button class="secondary" type="button" @click="copy">Copy fingerprint</button><button class="secondary" type="button" :disabled="!view.public_certificate_pem" @click="certificate">Download public certificate</button></div>
  <p class="note">Certificate rotation requires a separate protected local maintenance operation. Private keys are never displayed.</p>
  <div v-if="view.ssh" class="row"><strong>Dedicated SSH recovery</strong><span>{{view.ssh.running===true?'Listener active':view.ssh.running===false?'Off':'Not verified'}} · {{view.ssh.available===true?'OpenSSH installed':view.ssh.available===false?'OpenSSH unavailable':'Not verified'}}</span></div>
  <p v-if="!nativeDesktop" class="note">Pairing requires approval at the physical Worker console. This browser cannot mint new access credentials.</p>
  <p v-if="view.invitation&&!active" class="note">A local invitation is already open until {{fmt(view.invitation.expires)}}. You may cancel it here.</p>
  <div v-if="nativeDesktop&&view.can_pair" class="grid-actions support-pair-actions">
   <button type="button" :disabled="busy||!!view.invitation" @click="open('viewer',$event)">Pair viewer</button>
   <button type="button" :disabled="busy||!!view.invitation" @click="open('admin',$event)">Pair Admin</button>
   <button type="button" :disabled="busy||!!view.invitation||view.ssh?.available!==true||view.ssh?.configured!==true" @click="open('ssh',$event)">Pair SSH key</button>
   <button v-if="view.invitation&&!active" type="button" class="secondary" @click="cancelInvitation">Cancel invitation</button>
  </div>
  <p v-if="nativeDesktop&&view.ssh?.available===true&&view.ssh?.configured!==true" class="note">SSH recovery setup directory not prepared. The dedicated listener remains off.</p>
 </div>
 <GridToolbar v-if="view" label="Filter trusted devices"><label class="search-field"><span>Search devices</span><input v-model="search" type="search" placeholder="Fingerprint or role"></label><label><span>Role</span><select v-model="filter"><option value="all">All roles</option><option value="viewer">Viewer</option><option value="admin">Admin</option><option value="ssh">SSH</option></select></label></GridToolbar>
 <StandardGrid v-if="view" label="Trusted devices"><table class="standard-grid-table"><thead><tr><th scope="col">Device / role</th><th scope="col">State / expiry</th></tr></thead><tbody><tr v-if="!rows.length"><td colspan="2">No matching managed devices.</td></tr><tr v-for="device in rows" :key="device.key"><td><strong>{{device.kind}} · {{device.role}}</strong><small class="item-sub">{{device.fingerprint}}</small></td><td>{{device.state}}<small class="item-sub">{{fmt(device.expires)}}</small></td></tr></tbody></table></StandardGrid>
 <GridFooter v-if="view">{{rows.length}} of {{total}} managed devices<span v-if="view.legacy_count!==null"> · {{view.legacy_count}} original pins preserved</span></GridFooter>
 <Teleport to="body"><dialog ref="dialog" class="record-modal support-dialog" aria-labelledby="support-qr-title" @close="closed" @cancel.prevent="close"><header><h3 id="support-qr-title">{{phase==='confirm'?'Approve one '+chosen:'Private pairing invitation'}}</h3><button class="secondary" type="button" :disabled="busy&&phase==='confirm'" @click="close">Close</button></header>
 <div class="record-modal-body"><template v-if="phase==='confirm'"><p>Grant one {{chosen}} device for 30 days? The QR is valid on the private LAN for five minutes. Scan it only from the device you trust.</p><p v-if="role==='admin'">Admin includes Worker connection, lease, reviewed hosting agreement and dedicated VM preference controls.</p><p v-if="role==='ssh'">This grants an administrative recovery shell and can start the dedicated SSH listener. The private key stays on the requesting device.</p><p class="note">Existing credentials and Kamaji enrollment are preserved.</p></template>
 <template v-else-if="phase==='qr'&&matrix.length"><p class="note">Scan this on the requesting computer using the approved Worker pairing helper. Keep the QR private.</p><svg class="support-qr" role="img" aria-label="Private one-time pairing QR" :viewBox="'0 0 '+matrix.length+' '+matrix.length" shape-rendering="crispEdges"><rect :width="matrix.length" :height="matrix.length" fill="white"/><path :d="path" fill="black"/></svg><p>Expires {{fmt(active?.expires)}} · {{chosen}}</p></template><p v-else role="status">{{notice||'Invitation closed.'}}</p></div>
 <footer><div class="grid-actions"><button v-if="phase==='confirm'" type="button" class="secondary" :disabled="busy" @click="close">Cancel</button><button v-if="phase==='confirm'" type="button" :disabled="busy" @click="create">Create one-time QR</button><button v-else-if="phase==='qr'" type="button" class="secondary" @click="close">Cancel invitation</button><button v-else type="button" class="secondary" @click="close">Done</button></div></footer></dialog></Teleport>
</section>
</template>
<style scoped>
.admin-support{display:flex;flex-direction:column;gap:8px;min-width:0}
.support-head{display:flex;align-items:center;justify-content:space-between;gap:12px}
.support-head h2{margin:0}.support-head p{margin:3px 0 0}
.support-summary{border:1px solid var(--line);border-radius:6px;padding:10px;background:var(--white)}
.support-fingerprint{display:grid;gap:3px;min-width:0}.support-fingerprint input{min-width:0;width:100%;font-family:ui-monospace,monospace}
.support-pair-actions{flex-wrap:wrap}.support-summary .grid-actions{margin:8px 0}
.support-qr{display:block;width:min(285px,100%);aspect-ratio:1;margin:0 auto;background:white;border:1px solid var(--line)}
.admin-support .standard-grid{flex:auto;max-height:none}.admin-support .row code{overflow-wrap:anywhere;word-break:break-word;text-align:right}
</style>
