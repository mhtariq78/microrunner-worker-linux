<script setup>
import { onMounted, ref, computed } from 'vue';
import { worker } from './worker-api.js';
const emit=defineEmits(['checked']);
const view=ref(null), unit=ref('months'), amount=ref(1), onExpiry=ref('notify_and_relink');
const busy=ref(false), note=ref(''), failed=ref(false), confirm=ref(null), proposed=ref(null);
const max=computed(()=>view.value ? (unit.value==='years'?Math.floor(view.value.max_months/12):view.value.max_months) : 1);
const valid=computed(()=>Number.isInteger(amount.value)&&amount.value>=1&&amount.value<=max.value);
const expiry=computed(()=>view.value ? new Date(view.value.expires_at*1000).toLocaleString() : 'Not verified');
const approval=computed(()=>proposed.value?.action==='request');
function setUnit(){amount.value=1}
function open(action){
 if(busy.value||!view.value?.active||!valid.value||action==='request'&&view.value.pending_request)return;
 proposed.value={action,unit:unit.value,amount:amount.value,on_expiry:onExpiry.value,expected_revision:view.value.revision};
 confirm.value?.showModal();
}
async function run(command={action:'status'}){
 if(busy.value)return;
 busy.value=true; failed.value=false; note.value='';
 try{
  const received=await worker.enrollmentLease(command);
  view.value=received;
  emit('checked',received);
  onExpiry.value=received.on_expiry;
  if(command.action==='status' && received.unit && received.amount){unit.value=received.unit;amount.value=received.amount;}
  if(max.value<1){unit.value='months';amount.value=1;}
  if(command.action==='request'&&!received.pending_request){
   failed.value=true; note.value='Kamaji did not confirm the approval request. Check the lease before trying again.';
  }else if(!received.active){note.value='Lease expired. Re-link this worker through Pairing.';}
  else if(command.action==='refresh'){note.value='Lease refreshed by Kamaji.';}
 }catch(e){view.value=null;failed.value=true;note.value=typeof e==='string'?e:(e?.message||'Kamaji could not check this lease.');}
 finally{busy.value=false}
}
async function apply(){
 const command=proposed.value;
 proposed.value=null;
 confirm.value?.close();
 if(command)await run(command);
}
onMounted(()=>run());
</script>

<template>
 <section class="lease-settings" aria-labelledby="lease-title">
  <div class="surface-heading"><h3 id="lease-title">Enrollment lease</h3><button type="button" class="secondary" :disabled="busy" @click="run()">Check lease</button></div>
  <p class="note">Kamaji sets the expiry. When the lease ends, this worker can no longer accept new work and must re-link.</p>
  <div class="row"><strong>Expires</strong><span>{{ expiry }}</span></div>
  <p v-if="view?.active && view.pending_request" class="note" role="status">Pending admin approval: {{ view.pending_request.amount }} {{ view.pending_request.unit }}. This request does not change your current expiry.</p>
  <form v-if="view?.active" class="lease-fields" @submit.prevent="open('refresh')">
   <label><span>Duration</span><input v-model.number="amount" type="number" min="1" :max="max" required :disabled="busy"></label>
   <label><span>Unit</span><select v-model="unit" :disabled="busy" @change="setUnit"><option value="months">Months</option><option v-if="view.max_months>=12" value="years">Years</option></select></label>
   <label class="lease-expiry-field"><span>On expiry</span><select v-model="onExpiry" :disabled="busy"><option value="notify_and_relink">Notify and require re-link</option><option value="relink">Require re-link only</option></select></label>
   <div class="actions lease-actions">
    <button type="submit" :disabled="busy||!valid">Refresh lease</button>
    <button type="button" class="secondary" :disabled="busy||!valid||!!view.pending_request" @click="open('request')">Request approval</button>
   </div>
  </form>
  <dialog ref="confirm" class="lease-dialog" aria-labelledby="lease-confirm-title">
   <h3 id="lease-confirm-title">{{ approval ? 'Request admin approval?' : "Refresh enrollment lease?" }}</h3>
   <p class="note" v-if="approval">Ask an admin for a {{ proposed?.amount }} {{ proposed?.unit }} lease. Your current expiry stays in place unless approved.</p>
   <p v-else class="note">Kamaji will set a new expiry {{ proposed?.amount }} {{ proposed?.unit }} from now. The worker keeps the same enrollment.</p>
   <div class="actions"><button type="button" class="secondary" autofocus @click="confirm.close()">Cancel</button><button type="button" :disabled="busy||!proposed" @click="apply">{{ approval ? 'Request approval' : 'Refresh lease' }}</button></div>
  </dialog>
  <p v-if="busy||note" class="note" :role="failed?'alert':'status'">{{ busy?'Checking with Kamaji.':note }}</p>
 </section>
</template>

<style scoped>
.lease-settings{border-top:1px solid var(--line);padding-top:14px;margin:0 0 16px}
.lease-fields{display:flex;align-items:flex-end;gap:8px;flex-wrap:wrap}
.lease-fields label{display:grid;gap:4px;min-width:0}
.lease-fields label:first-child{flex:0 0 54px}
.lease-fields label:nth-child(2){flex:0 0 76px}
.lease-fields .lease-expiry-field{flex:1 0 126px}
.lease-fields input,.lease-fields select{width:100%;min-width:0;height:30px;padding:4px 6px;font-size:11px}
.lease-fields label>span{font-size:11px}
.lease-fields .lease-actions{gap:5px;flex-wrap:wrap;margin:0}
.lease-fields .lease-actions button{min-height:30px;padding:4px 7px;font-size:11px}
.lease-dialog{max-width:min(370px,calc(100vw - 32px));color:var(--ink);background:var(--white);border:1px solid var(--line);border-radius:8px;padding:16px}
.lease-dialog::backdrop{background:#30363a66}
.lease-dialog .actions{justify-content:flex-end;margin-bottom:0}
</style>
