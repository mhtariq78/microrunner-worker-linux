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
        <div class="runtime-mode-heading"><strong>Podman (Linux)</strong><span class="pill">{{view.qualification==="not_reported"?"Qualification not reported":"Not qualified"}}</span></div>
        <p class="note">{{view.environment}} · {{view.podman_detected?'Podman detected':'Podman not found at standard paths'}} · cgroup v2 {{view.cgroup_v2?'detected':'not detected'}}</p>
        <p class="note">{{view.qualification==="not_reported"?"This runtime inventory does not report signed service qualification; check the live Agreements status.":"No runtime fixture has been run by this build. Service tests and agreements are not enabled."}}</p>
      </article>
      <article class="runtime-mode">
        <div class="runtime-mode-heading"><strong>Tiny Linux VM</strong><span class="pill">{{view.tiny_linux?.state ?? 'Preflight unavailable'}}</span></div>
        <p class="note">Opt-in on a dedicated host or VM only. Preflight does not qualify a guest or enable jobs.</p>
        <ul v-if="view.tiny_linux" class="note">
          <li v-for="check in view.tiny_linux.checks" :key="check.label">{{check.passed ? 'Pass' : 'Not verified'}}: {{check.label}}</li>
        </ul>
      </article>
    </div>
    <p class="note runtime-caution">Hardware and executable detection never authorizes a job.</p>
  </section>
</template>
