<script setup>
import { computed, onMounted, ref } from 'vue';
const props=defineProps({snapshot:{type:Function,required:true},showPodmanSetup:Boolean});
const reading=ref(null), pending=ref(false), unavailable=ref(false);
const mib=n=>Number.isFinite(n)?n.toLocaleString()+' MiB':'Not measured';
const gib=n=>Number.isFinite(n)?(n/1073741824).toFixed(2)+' GiB':'Not measured';
const statuses={
 podman_not_detected:'Podman not detected',
 cgroup_v2_not_detected:'cgroup v2 not detected',
 memory_not_measured:'Memory not measured',
 below_baseline:'Installed memory below the planning baseline',
 insufficient_available_memory:'Not enough available memory',
 detected_not_qualified:'Prerequisites detected; service qualification is separate',
};
const system=computed(()=>reading.value?.system);
const setup=computed(()=>reading.value?.setup);
const runtime=computed(()=>reading.value?.runtime);
const detected=value=>value===true?'Detected':value===false?'Not detected':'Not checked';
async function refresh(){
 if(pending.value)return;
 pending.value=true; unavailable.value=false;
 try{const next=await props.snapshot();if(next?.system?.scope!=='host'||!next?.setup)throw new Error();
 reading.value=next;}catch{reading.value=null;unavailable.value=true;}
 finally{pending.value=false;}
}
onMounted(refresh);
</script>

<template>
 <section class="native-settings" aria-labelledby="debian-system-heading">
  <div class="native-heading">
   <h2 id="debian-system-heading">Debian system</h2>
   <button type="button" class="secondary" :disabled="pending" @click="refresh">Refresh</button>
  </div>
  <p v-if="pending" class="note" role="status">Reading Debian system settings…</p>
  <p v-else-if="unavailable" class="note" role="status">Debian system readings are unavailable.</p>
  <template v-if="system">
   <dl class="native-grid">
    <div><dt>CPU threads available</dt><dd>{{system.cpu_threads??'Not measured'}}</dd></div>
    <div><dt>Load average (1 / 5 / 15 min)</dt><dd>{{system.load_average?.join(' / ')??'Not measured'}}</dd></div>
    <div><dt>Available RAM</dt><dd>{{mib(system.memory?.available_mib)}} of {{mib(system.memory?.total_mib)}}</dd></div>
    <div><dt>Root filesystem</dt><dd>{{gib(system.root_filesystem?.available_bytes)}} free of {{gib(system.root_filesystem?.total_bytes)}}</dd></div>

    <div v-if="!showPodmanSetup"><dt>Podman prerequisites</dt><dd>{{statuses[setup?.status]??'Not measured'}}</dd></div>
    <div><dt>Planning memory baseline</dt><dd>{{mib(setup?.planning_baseline_mib)}}</dd></div>
   </dl>

   <section v-if="showPodmanSetup" class="podman-checklist" aria-labelledby="podman-setup-heading">
    <h3 id="podman-setup-heading">Podman setup</h3>
    <p class="note">{{statuses[setup?.status]??'No setup evidence yet'}}</p>
    <dl class="native-grid">
     <div><dt>Podman executable</dt><dd>{{detected(runtime?.podman_detected)}}</dd></div>
     <div><dt>cgroup v2</dt><dd>{{detected(runtime?.cgroup_v2)}}</dd></div>
     <div><dt>Rootless Worker context</dt><dd>Not checked</dd></div>
     <div><dt>Podman storage</dt><dd>Not checked</dd></div>
     <div><dt>Service images and cache</dt><dd>Not checked</dd></div>
     <div><dt>Service warmup and qualification</dt><dd>Not checked</dd></div>
    </dl>
    <p class="note">Before enabling jobs, verify rootless Podman and storage under the Worker account, load the approved service images, then test warmup and service qualification. This check does not install or start anything.</p>
   </section>
   <p class="note">System readings are read-only. Network changes require the Debian administrator.</p>
  </template>
 </section>
</template>

<style scoped>
.native-settings{border-bottom:1px solid var(--line);padding-bottom:12px;margin-bottom:16px}
.native-heading{display:flex;align-items:center;justify-content:space-between;gap:8px}
.native-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:8px 0}
.native-grid dt,.native-interfaces caption{font-weight:600}
.native-grid dd{margin:2px 0 0;overflow-wrap:anywhere}
.native-interfaces{width:100%;border-collapse:collapse}
.native-interfaces caption,.native-interfaces th,.native-interfaces td{text-align:left;padding:4px 8px}
.native-interfaces th,.native-interfaces td{border-bottom:1px solid var(--line)}
</style>
