<script setup>
import {onMounted, onUnmounted, ref, computed,watch} from 'vue';
import {invoke} from './linux-bridge.js';
const props=defineProps({qualification:Object,linked:Boolean,managementAccess:Boolean});
const emit=defineEmits(['preferences-updated','open-vm-settings']);
const view=ref(null), busy=ref(false), error=ref('');
const control=ref(null),preferenceBusy=ref(false),preferenceNote=ref(''),confirmation=ref(null);
const effective=computed(()=>control.value?.can_manage?control.value:view.value?.tiny_linux);
const proposed=computed(()=>effective.value?.opted_in===true?'disable':'enable');
const canToggle=computed(()=>props.managementAccess&&control.value?.can_manage===true&&!preferenceBusy.value&&(control.value.opted_in===true||control.value.can_enable===true));
async function preference(mode='status'){
 if(!props.managementAccess||preferenceBusy.value)return;
 preferenceBusy.value=true;preferenceNote.value='';
 try{
  const command={action:'virtualization',mode,...(mode==='status'?{}:{expected:control.value?.opted_in===true})};
  const result=await invoke('worker_virtualization',{command});
  if(!props.managementAccess)return;
  if(result?.qualified!==false||result?.dispatch_enabled!==false||result?.can_manage!==true){control.value=null;preferenceNote.value=result?.reason??'Dedicated VM setup control is unavailable.';return;}
  control.value=result;preferenceNote.value=result.reason??'';
  if(mode!=='status'){emit('preferences-updated');void refresh();}
 }catch{control.value=null;preferenceNote.value='Dedicated VM setup control is unavailable.';}
 finally{preferenceBusy.value=false;}
}
async function apply(){
 if(!canToggle.value)return;
 confirmation.value?.close();await preference(proposed.value);
}
watch(()=>props.managementAccess,(allowed)=>{if(allowed)void preference();else{control.value=null;confirmation.value?.close();}});
let timer;
async function refresh() {
  if (busy.value) return;
  busy.value=true; error.value='';
  try { view.value=await invoke('worker_runtime_settings',{command:{action:'snapshot'}}); }
  catch { view.value=null; error.value='Runtime inventory unavailable.'; }
  finally {busy.value=false;}
}
defineExpose({refresh,busy});
onMounted(()=>{void refresh();if(props.managementAccess)void preference();timer=setInterval(refresh,6000);});
onUnmounted(()=>clearInterval(timer));
</script>
<template>
  <section class="runtime-panel" aria-label="Service runtime">
    <p v-if="error" class="note" role="alert">{{error}}</p>
    <div v-if="view" class="runtime-modes">
      <article class="runtime-mode">
        <div class="runtime-mode-heading"><strong>Podman (Linux)</strong><span class="pill">{{view.qualification==="signed_release_verified"?"Signed release verified":view.qualification==="not_reported"?"Qualification not reported":"Not qualified"}}</span></div>
        <p class="note">{{view.environment}} · {{view.podman_detected?'Podman detected':'Podman not found at standard paths'}} · cgroup v2 {{view.cgroup_v2?'detected':'not detected'}}</p>
        <p class="note">{{view.qualification==="signed_release_verified"?"Verified signed service scopes for the installed build. Live consent, capacity and signed dispatch poll are separate.":view.qualification==="not_reported"?"This runtime inventory does not report signed service qualification; check the live Agreements status.":"No runtime fixture has been run by this build. Service tests and agreements are not enabled."}}</p>
        <div v-if="view.qualified_release" class="data-list" aria-label="Verified Podman qualification scopes">
          <p class="note">Signed release expires {{new Date(view.qualified_release.expires_at*1000).toLocaleString()}}</p>
          <div v-for="scope in view.qualified_release.scopes" :key="scope.service+':'+scope.variant" class="row">
            <strong>{{scope.service}}</strong><span>{{scope.variant}} · {{scope.memory_mib}} MiB · {{scope.cpu_milli}}m CPU · {{scope.seconds}} s maximum</span>
          </div>
        </div>
      </article>
      <article class="runtime-mode">
        <div class="runtime-mode-heading"><strong>Tiny Linux VM</strong><span class="pill">{{effective?.state ?? 'Preflight unavailable'}}</span></div>
        <p class="note">Opt-in on a dedicated host or VM only. Preflight does not qualify a guest or enable jobs.</p>
        <ul v-if="effective?.checks || view.tiny_linux?.checks" class="note">
          <li v-for="check in (effective?.checks ?? view.tiny_linux?.checks ?? [])" :key="check.label">{{check.passed ? 'Pass' : 'Not verified'}}: {{check.label}}</li>
        </ul>
        <p class="note" v-if="!control?.checks">These are passive viewer checks. A restricted UI may not see the KVM device available to the dedicated VM runtime.</p>
        <div v-if="props.managementAccess" class="actions">
          <button type="button" class="secondary" :disabled="preferenceBusy" @click="preference()">Check VM prerequisites</button>
          <button type="button" class="secondary" @click="emit('open-vm-settings')">VM settings</button>
          <button type="button" :disabled="!canToggle" @click="confirmation?.showModal()">{{effective?.opted_in?'Disable VM runtime':'Enable VM runtime'}}</button>
        </div>
        <p v-if="preferenceNote" class="note" role="status">{{preferenceNote}}</p>
        <dialog ref="confirmation" aria-labelledby="vm-optin-title">
          <h3 id="vm-optin-title">{{effective?.opted_in?'Disable dedicated VM runtime?':'Enable dedicated VM runtime?'}}</h3>
          <p class="note">This changes only the dedicated host preference. It does not start or stop any guest, modify BIOS, enable nested virtualization, qualify services, or authorize jobs.</p>
          <div class="actions"><button type="button" class="secondary" @click="confirmation.close()">Cancel</button><button type="button" :disabled="!canToggle" @click="apply">Confirm</button></div>
        </dialog>
      </article>
    </div>
        <article v-if="view?.podman_admission" class="runtime-mode" aria-label="Kamaji dispatch evidence">
      <div class="runtime-mode-heading"><strong>Kamaji scope readiness</strong><span class="pill">Fresh server recheck</span></div>
      <div v-for="s in view.podman_admission.scopes" :key="s.service+':'+s.variant" class="row"><strong>{{s.service}} · {{s.variant}}</strong><span :class="{'good':s.state==='eligible'}">{{s.state==='eligible'?'Eligible for selection':s.state==='held'?'Held':'Not verified'}}</span></div>
      <p class="note">A scope recheck confirms current admission, agreement and signed poll evidence. Job capacity and reservation are still checked by Kamaji.</p>
    </article>
    <p class="note runtime-caution">Hardware and executable detection never authorizes a job.</p>
  </section>
</template>
