<script setup>
import {onMounted, ref} from 'vue';
const props = defineProps({enrollment:{type:Object,required:true}});
const s=ref(null), pending=ref(false), message=ref(''), error=ref(''), csr=ref(''), review=ref(null), certificate=ref(null), revoke=ref('');
async function run(operation, fallback) {
 if(pending.value)return;
 pending.value=true; error.value=''; message.value='';
 try { await operation(); } catch { error.value=fallback; }
 finally {pending.value=false;}
}
async function read() {s.value=null; s.value=await props.enrollment.status();}
function refresh() {
 review.value=null; revoke.value=''; certificate.value=null; csr.value='';
 return run(read,'Could not read browser access status.');
}
function inspectCsr() {
 review.value=null; certificate.value=null;
 return run(async()=>{review.value=await props.enrollment.review(csr.value,s.value.worker_id);csr.value='';},
 'Request not reviewed. Use one public PEM certificate request and verify local admin authorization.');
}
function approve() {
 const decision=review.value; if(!decision)return;
 review.value=null; certificate.value=null;
 return run(async()=>{certificate.value=await props.enrollment.approve(decision);
 message.value='Certificate issued. Import it on the requesting device with its original private key.';
 try {await read();} catch {error.value='Could not refresh browser access status.';}
 },'Approval was not confirmed. Check browser access status before trying again.');
}
function revokeDevice() {
 const fingerprint=revoke.value; if(!fingerprint)return;
 revoke.value='';
 return run(async()=>{await props.enrollment.revoke(s.value.worker_id,fingerprint);
 message.value='Device revoked.';
 try {await read();} catch {error.value='Could not refresh browser access status.';}
 },'Revocation was not confirmed. Check browser access status before trying again.');
}
onMounted(refresh);
</script>

<template>
 <section class="native-enrollment" aria-labelledby="browser-access-heading">
  <div class="enrollment-title">
   <h2 id="browser-access-heading">HTTPS browser access</h2>
   <button type="button" class="secondary" :disabled="pending" @click="refresh">Refresh</button>
  </div>
  <p v-if="pending" class="note" role="status">Contacting the local console.</p>
  <p v-if="error" class="note" role="alert">{{error}}</p>
  <p v-if="message" class="note" role="status">{{message}}</p>
  <p v-if="!pending && s?.state==='unavailable'" class="note">Browser certificate enrollment is not enabled in this build. This does not indicate whether the LAN HTTPS listener is running.</p>
  <template v-if="s?.state==='ready'">
   <p class="note">Worker: <code>{{s.worker_id}}</code></p>
   <p v-if="!s.can_manage" class="note">A locally authorized Debian admin session is required to change access.</p>
   <h3>Browser devices</h3>
   <p v-if="!s.devices.length" class="note">No devices listed.</p>
   <ul v-else class="device-list">
    <li v-for="d in s.devices" :key="d.fingerprint">
     <code>{{d.fingerprint}}</code>
     <span>{{d.state}} · expires {{new Date(d.valid_until*1000).toLocaleString()}}</span>
     <button v-if="s.can_manage && d.state==='active' && !review && !revoke" type="button" class="secondary" :disabled="pending" @click="revoke=d.fingerprint">Revoke device</button>
    </li>
   </ul>
   <div v-if="s.can_manage && revoke" class="decision" role="group" aria-label="Confirm device revocation">
    <p>Revoke browser access for <code>{{revoke}}</code> on <code>{{s.worker_id}}</code>?</p>
    <button type="button" class="secondary" :disabled="pending" @click="revoke=''">Cancel</button>
    <button type="button" :disabled="pending" @click="revokeDevice">Confirm revocation</button>
   </div>
   <form v-else-if="s.can_manage && !review && !certificate" @submit.prevent="inspectCsr">
    <label for="https-browser-csr">Public certificate request (PEM)</label>
    <textarea id="https-browser-csr" v-model="csr" :disabled="pending" rows="4" maxlength="16384" autocomplete="off" spellcheck="false" />
    <p class="note">Generate the request on the browser device. Keep its private key there.</p>
    <button type="submit" :disabled="pending || !csr.trim()">Review request</button>
   </form>
   <div v-if="s.can_manage && review" class="decision" role="group" aria-label="Confirm certificate approval">
    <p>Confirm the request fingerprint on the browser device before approving.</p>
    <dl>
      <dt>Worker</dt><dd><code>{{review.worker_id}}</code></dd>
      <dt>Request fingerprint (SHA-256)</dt><dd><code>{{review.csr_fingerprint}}</code></dd>
    </dl>
    <button type="button" class="secondary" :disabled="pending" @click="review=null">Cancel</button>
    <button type="button" :disabled="pending" @click="approve">Approve request</button>
   </div>
  </template>
  <div v-if="certificate">
   <label for="https-browser-certificate">Issued public certificate (PEM)</label>
   <textarea id="https-browser-certificate" :value="certificate.public_certificate_pem" rows="4" readonly spellcheck="false" />
   <p class="note">Certificate fingerprint: <code>{{certificate.certificate_fingerprint}}</code></p>
   <button type="button" class="secondary" @click="certificate=null">Done</button>
  </div>
 </section>
</template>

<style scoped>
.native-enrollment{border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:16px}
.enrollment-title{display:flex;align-items:center;justify-content:space-between;gap:8px}
.device-list{list-style:none;padding:0}
.device-list li{display:grid;gap:4px;padding:8px 0;border-bottom:1px solid var(--line)}
.device-list button{justify-self:start}
.native-enrollment code{overflow-wrap:anywhere}
.native-enrollment label{display:block;font-weight:600}
.native-enrollment textarea{display:block;width:100%;max-width:100%;box-sizing:border-box;margin:4px 0;resize:vertical}
.decision{padding:8px 0}.decision button+button{margin-left:8px}
</style>
