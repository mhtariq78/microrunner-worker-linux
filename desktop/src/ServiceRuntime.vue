<script setup>
import {onMounted, onUnmounted, ref} from 'vue';
import {invoke} from './linux-bridge.js';
defineProps({qualification:Object,linked:Boolean});
defineEmits(['preferences-updated']);
const view=ref(null), busy=ref(false), error=ref('');
let timer;
async function refresh() {
  if (busy.value) return;
  busy.value=true; error.value='';
  try { view.value=await invoke('worker_runtime_settings',{command:{action:'snapshot'}}); }
  catch { view.value=null; error.value='Runtime inventory unavailable.'; }
  finally {busy.value=false;}
}
defineExpose({refresh,busy});
onMounted(()=>{void refresh();timer=setInterval(refresh,6000);});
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
        <div class="runtime-mode-heading"><strong>Tiny Linux VM</strong><span class="pill">{{view.tiny_linux?.state ?? 'Preflight unavailable'}}</span></div>
        <p class="note">Opt-in on a dedicated host or VM only. Preflight does not qualify a guest or enable jobs.</p>
        <ul v-if="view.tiny_linux" class="note">
          <li v-for="check in view.tiny_linux.checks" :key="check.label">{{check.passed ? 'Pass' : 'Not verified'}}: {{check.label}}</li>
        </ul>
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
