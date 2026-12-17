<script setup>
import {onMounted, onUnmounted, ref} from 'vue';
import {invoke} from './linux-bridge.js';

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
        <div class="runtime-mode-heading"><strong>Podman (Linux)</strong><span class="pill">Qualification unknown</span></div>
        <p class="note">{{view.environment}} · {{view.podman_detected?'Podman binary detected':'Podman binary not found at standard paths'}} · cgroup v2 {{view.cgroup_v2?'detected':'not detected'}}</p>
        <p class="note">Only runtime on this Worker. Detection does not verify execution or authorize jobs.</p>
      </article>
      <article class="runtime-mode">
        <h3>Service qualification</h3>
        <p class="note">This build has no authenticated Kamaji qualification feed. The rows below are known review candidates, not available services or agreements.</p>
        <ul class="podman-services" aria-label="Podman service candidates">
          <li v-for="service in view.services" :key="service.id">
            <span>{{ service.name }}</span><span class="pill">Unknown</span>
          </li>
        </ul>
      </article>
    </div>
  </section>
</template>
<style scoped>
.podman-services { list-style: none; padding: 0; margin-block: .5rem 0; }
.podman-services li { display: flex; justify-content: space-between; align-items: center; gap: .5rem; padding: .35rem 0; }
</style>
