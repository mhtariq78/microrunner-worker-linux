<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue';
import { localKamajiEnrollment } from './linux-bridge.js';
import { worker } from './worker-api.js';
import EnrollmentLease from './EnrollmentLease.vue';
import {connectionProfile,readyProfile,canRetryEnrollment} from './connection-profile.js';

// This component is mounted only by the local Tauri window.
const emit=defineEmits(['connected','lease-checked','edit-profile']);
const props=defineProps({checking:Boolean,lastCheckIn:{type:String,default:'Not verified yet'}});
const model=ref(null), code=ref(''), busy=ref(false), error=ref('');
const profile=ref(null), profileError=ref(''), retryable=ref(false), emailRecovery=ref(false);
const profileReady=computed(()=>readyProfile(profile.value));
async function readSavedProfile(){
  profileError.value='';
  try{ profile.value=connectionProfile(await worker.settings({action:'snapshot'})); }
  catch{ profile.value=null;profileError.value='Could not read the saved Worker Profile. Open Settings.'; }
}
const askLease=ref(false), unit=ref('months'), amount=ref(1), expiry=ref('notify_and_relink');
const max=computed(()=>unit.value==='years'?3:36);
const leaseValid=computed(()=>!askLease.value || (Number.isInteger(amount.value) && amount.value>=1 && amount.value<=max.value));
const copy={
  not_linked:'Send a code to the verified operator email to connect this Worker.',
  registered:'Use the same Worker identity to check or renew the connection.',
  code_sent:'Open the Kamaji email, copy its verification code, and paste it below.',
  pending_approval:'Waiting for Kamaji Admin approval. Status updates automatically.',
  relink_requesting:'Sending the signed reconnection request. No email code is needed.',
  checking:'Kamaji accepted the check-in. Hosting eligibility is checked separately.',
  rejected:'Kamaji Admin declined the request. No credential was changed.',
  expired:'The verification or approval window expired. Request a fresh code.',
};
const errors={
  email_reverification_required:'Email verification is required for this connection. Use Verify email below.',
  local_admin_required:'Open the native Worker as mr-admin at the Debian console.',
  service_unavailable:'The local enrollment service or Kamaji is unavailable. No credential was changed.',
  busy:'The Worker is checking in. Try again shortly.',
  invalid_request:'This action was refused.',
  invalid_email:'Enter a valid operator email.',
  invalid_profile:'Enter valid Worker and operator details.',
  invalid_lease:'Choose a lease duration within the supported range.',
  rate_limited:'A code is already active or the request limit was reached. Wait before requesting another.' ,
  invalid_code:'Paste the 26 characters from the Kamaji email.',
  code_rejected:'Kamaji rejected that code. Check the latest email and try again.',
  other_enrollment_pending:'Another enrollment is pending. Finish or cancel it before starting here.',
};
const phase=computed(()=>model.value?.state ?? 'not_linked');
const codeClean=computed(()=>code.value.toUpperCase().replace(/[\s-]/g,''));
const confirmed=computed(()=>props.checking||phase.value==='checking');
const canStart=computed(()=>!confirmed.value && !!model.value && ['not_linked','registered','rejected','expired'].includes(phase.value));
async function run(action, data={}) {
  if(busy.value) return;
  busy.value=true; error.value=''; retryable.value=false;
  try {
    const result=await (action==='request'
      ? (data.force_email?localKamajiEnrollment({action,...data}):worker.requestPairingEmail(data.email,data.profile,data.requested_lease))
      : action==='verify'?worker.verifyPairingCode(data.code)
      : localKamajiEnrollment({action,...data}));
    if(errors[result?.state]) { if(result.state==='email_reverification_required'){emailRecovery.value=true;model.value={...result,state:'registered'};} error.value=errors[result.state]; retryable.value=canRetryEnrollment(action,result.state); return; }
    if(!Object.hasOwn(copy,result?.state)) throw new Error('Could not read Kamaji enrollment.');
    model.value=result;
    if(result.state==='code_sent'||result.state==='checking')emailRecovery.value=false;
    if(result.state==='checking') emit('connected');
  } catch(e) {
    error.value=String(e?.message ?? e);
  } finally { busy.value=false; }
}
async function sendCode(forceEmail=false){
  if(busy.value||!leaseValid.value)return;
  await readSavedProfile();
  if(!profileReady.value){profileError.value='Complete and save Worker Profile in Settings first.';return;}
  const address=profile.value.email;
  const fields={email:address,profile:profile.value};
  if(forceEmail)fields.force_email=true;
  if(askLease.value)fields.requested_lease={unit:unit.value,amount:amount.value,on_expiry:expiry.value};
  return run('request',fields);
}
async function verify() {
  if(!/^[A-Z2-7]{26}$/.test(codeClean.value)) {error.value=errors.invalid_code; return;}
  const value=codeClean.value; code.value='';
  await run('verify',{code:value});
}
let approvalTimer;
onMounted(()=>{
  void readSavedProfile();
  void run('status');
  approvalTimer=setInterval(()=>{
    if(['pending_approval','relink_requesting'].includes(phase.value) && (!error.value||retryable.value)) void run('approval');
    else if(!model.value && retryable.value) void run('status');
  },3000);
});
onUnmounted(()=>clearInterval(approvalTimer));
</script>

<template>
  <section class="surface" aria-labelledby="kamaji-local-enrollment">
    <div class="surface-heading">
      <h3 id="kamaji-local-enrollment">Kamaji enrollment</h3>
      <span v-if="confirmed" class="pill good" role="status">Checking in</span>
      <button v-else class="secondary" type="button" :disabled="busy" @click="run('status')">Refresh</button>
    </div>
    <div v-if="confirmed" class="row"><strong>Last verified check-in</strong><span>{{lastCheckIn}}</span></div>
    <p v-if="phase==='checking'&&!props.checking" class="note" role="status">{{copy.checking}}</p>
    <p v-else-if="model&&!confirmed" class="note" role="status">{{ copy[phase] }}</p>
    <p v-if="error" class="note" role="alert">{{ error }}</p>
    <form v-if="canStart" class="fields" @submit.prevent="sendCode(false)">
      <div class="row"><strong>Worker</strong><span>{{profile?.worker_name||'Profile not complete'}}</span></div>
      <div class="row"><strong>Operator</strong><span>{{profile?.operator_name||'Not set'}} · {{profile?.email||'Email not set'}}</span></div>
      <button class="secondary" type="button" @click="emit('edit-profile')">Edit Worker Profile in Settings</button>
      <p v-if="profileError||!profileReady" class="note" role="status">{{profileError||'Complete and save Worker Profile in Settings first.'}}</p>
      <details>
        <summary>Request an enrollment lease (optional)</summary>
        <label class="check"><input v-model="askLease" type="checkbox"> Include a lease request</label>
        <template v-if="askLease">
          <label><span>Requested duration</span><input v-model.number="amount" type="number" min="1" :max="max" required></label>
          <label><span>Requested unit</span><select v-model="unit" @change="amount=1"><option value="months">Months</option><option value="years">Years</option></select></label>
          <label><span>Requested action on expiry</span><select v-model="expiry"><option value="notify_and_relink">Notify and require re-link</option><option value="relink">Require re-link only</option></select></label>
          <p class="note">Kamaji Admin must approve the requested lease.</p>
        </template>
      </details>
      <div class="actions">
        <button v-if="!emailRecovery" :disabled="busy||!leaseValid||!profileReady">{{ model.relink?'Reconnect':'Send verification code' }}</button>
        <button v-else type="button" :disabled="busy||!profileReady" @click="sendCode(true)">Verify email</button>
      </div>
    </form>
    <form v-if="phase==='code_sent'" class="fields" @submit.prevent="verify">
      <label><span>Verification code</span><input v-model="code" type="text" maxlength="64" autocomplete="one-time-code" :spellcheck="false" autocapitalize="characters" required></label>
      <div class="actions"><button :disabled="busy">Verify code</button></div>
    </form>
    <div v-if="phase==='pending_approval'" class="note" role="status">{{busy?'Checking approval…':'Waiting for approval'}}</div>
    <EnrollmentLease v-if="model?.relink||phase==='checking'" :key="phase==='checking'?'current':'known'" @checked="emit('lease-checked',$event)"/>
  </section>
</template>
