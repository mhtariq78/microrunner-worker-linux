<script setup>
import {computed,onMounted,ref,watch} from 'vue';
import {invoke} from './linux-bridge.js';
import GridFooter from './GridFooter.vue';
const props=defineProps({managementAccess:Boolean});
const view=ref(null),busy=ref(false),notice=ref(''),dirty=ref(false);
const empty=()=>({vcpu:null,ram_mib:null,disk_gib:null,use_kvm:false,graphics_3d:false});
const draft=ref(empty());
const cap=computed(()=>view.value?.capacity??{});
const canEdit=computed(()=>props.managementAccess&&view.value?.can_edit===true&&!busy.value);
const measurable=n=>Number.isSafeInteger(n)&&n>=0;
const fmt=(n,unit='')=>measurable(n)?n.toLocaleString()+(unit?' '+unit:''):'Not measured';
const tri=v=>v===true?'Available':v===false?'Not available':'Not verified';
const valid=computed(()=>canEdit.value&&dirty.value&&
 [['vcpu','cpu_budget_threads',1],['ram_mib','memory_budget_mib',128],['disk_gib','disk_budget_gib',1]].every(([k,b,min])=>measurable(draft.value[k])&&draft.value[k]>=min&&measurable(cap.value[b])&&draft.value[k]<=cap.value[b])&&
 (!draft.value.use_kvm||cap.value.kvm_accessible===true)&&draft.value.graphics_3d===false);
function accept(result){
 if(result?.schema!==1||!Number.isSafeInteger(result.revision)||result.can_manage!==true||result.qualified!==false||result.dispatch_enabled!==false||!result.capacity||!Array.isArray(result.catalog))throw Error('VM resource settings unavailable.');
 view.value=result;draft.value=result.allocation?{...result.allocation}:empty();dirty.value=false;
}
async function refresh(){
 if(!props.managementAccess||busy.value||dirty.value)return;
 busy.value=true;notice.value='';
 try{accept(await invoke('worker_virtualization',{command:{action:'virtualization',mode:'settings_status'}}));}
 catch{view.value=null;notice.value='VM resource settings unavailable on this build or device.';}
 finally{busy.value=false;}
}
function edit(){dirty.value=JSON.stringify(draft.value)!==JSON.stringify(view.value?.allocation??empty());notice.value='';}
function discard(){draft.value=view.value?.allocation?{...view.value.allocation}:empty();dirty.value=false;notice.value='Edits discarded.';}
function showLeaveWarning(){notice.value='Save or cancel the VM resource edits before leaving.';}
async function save(){
 if(!valid.value)return;
 const revision=view.value.revision;
 busy.value=true;notice.value='';
 try{
  const result=await invoke('worker_virtualization',{command:{action:'virtualization',mode:'settings_save',expected_revision:revision,allocation:{...draft.value}}});
  if(result?.revision!==revision+1)throw Error();
  accept(result);notice.value='VM planning preferences saved. No guest or service started.';
 }catch{notice.value='Save was not confirmed. Cancel edits and refresh current resources before retrying.';}
 finally{busy.value=false;}
}
watch(()=>props.managementAccess,allowed=>{if(allowed)void refresh();else{view.value=null;draft.value=empty();dirty.value=false;notice.value='';}});
onMounted(refresh);
defineExpose({dirty,showLeaveWarning});
</script>
<template>
 <section class="vm-settings" aria-label="Virtualization settings">
  <header class="vm-settings-heading"><div><h2>VM resource settings</h2><p class="note">Set desired limits for a dedicated VM runtime. Actual reservations and guest qualification are separate.</p></div><button type="button" class="secondary" :disabled="busy||dirty||!managementAccess" @click="refresh">Refresh</button></header>
  <p v-if="!managementAccess" class="note" role="status">Paired Admin access is required to configure VM resources. Runtime inventory remains available.</p>
  <p v-if="notice" class="note" role="status">{{notice}}</p>
  <template v-if="view">
   <p class="note">Measured {{Number.isSafeInteger(cap.sampled_at)?new Date(cap.sampled_at*1000).toLocaleString():'time unavailable'}}. Existing runtime must be off before editing.</p>
   <form @submit.prevent="save">
    <div class="vm-allocation" role="group" aria-label="VM allocation">
     <strong>Resource</strong><strong>Available / planning budget</strong><strong>Desired allocation</strong>
     <label for="vm-vcpu">vCPU threads</label><span>{{fmt(cap.threads)}} measured · {{fmt(cap.cpu_budget_threads)}} budget <small>Reserve {{fmt(cap.cpu_reserve_threads)}} thread</small></span><input id="vm-vcpu" v-model.number="draft.vcpu" type="number" step="1" min="1" :max="cap.cpu_budget_threads??undefined" :disabled="!canEdit||!cap.cpu_budget_threads" @input="edit">
     <label for="vm-memory">Memory (MiB)</label><span>{{fmt(cap.available_mib,'MiB')}} of {{fmt(cap.total_mib,'MiB')}} <small>{{fmt(cap.memory_budget_mib,'MiB')}} budget; reserve {{fmt(cap.memory_reserve_mib,'MiB')}}</small></span><input id="vm-memory" v-model.number="draft.ram_mib" type="number" step="1" min="128" :max="cap.memory_budget_mib??undefined" :disabled="!canEdit||!cap.memory_budget_mib" @input="edit">
     <label for="vm-disk">Disk (GiB)</label><span>{{fmt(cap.storage_gib,'GiB')}} free <small>{{fmt(cap.disk_budget_gib,'GiB')}} budget; reserve {{fmt(cap.disk_reserve_gib,'GiB')}}</small></span><input id="vm-disk" v-model.number="draft.disk_gib" type="number" step="1" min="1" :max="cap.disk_budget_gib??undefined" :disabled="!canEdit||!cap.disk_budget_gib" @input="edit">
     <span>VT-x / AMD-V</span><span>{{tri(cap.virtualization_exposed)}}<small>Host firmware or VMware controls exposure.</small></span><span class="note">Host setting</span>
     <label for="vm-kvm">KVM acceleration</label><span>{{tri(cap.kvm_accessible)}}<small>Dedicated runtime API check.</small></span><label class="vm-check"><input id="vm-kvm" v-model="draft.use_kvm" type="checkbox" :disabled="!canEdit||(cap.kvm_accessible!==true&&!draft.use_kvm)" @change="edit"> Use KVM</label>
     <label for="vm-3d">3D acceleration</label><span>{{tri(cap.graphics_acceleration)}}<small>Graphics fixture required.</small></span><label class="vm-check"><input id="vm-3d" type="checkbox" :checked="draft.graphics_3d" disabled> Enable 3D</label>
    </div>
    <p v-if="dirty&&!valid" class="note" role="status">Enter numeric limits within the measured budgets; unsupported acceleration cannot be enabled.</p><p class="note">Storage: <code>{{cap.storage_path}}</code>. Resource budgets are planning limits, not reserved or allocated capacity.</p>
    <GridFooter label="VM settings status">
     {{dirty?'Unsaved changes':view.allocation?(view.within_measured_budget?'Saved within measured budget':'Saved; exceeds current measured budget'):'No settings saved'}}
     <template #actions><button class="secondary" type="button" :disabled="!dirty||busy" @click="discard">Cancel</button><button type="submit" :disabled="!valid">Save</button></template>
    </GridFooter>
   </form>
   <article class="runtime-mode" aria-label="VM image catalog">
    <div class="runtime-mode-heading"><strong>VM image catalog</strong><span class="pill">Qualification pending</span></div>
    <div v-for="image in view.catalog" :key="image.name" class="row"><strong>{{image.name}}</strong><span>{{image.state}}<small class="item-sub">Minimum RAM/disk/CPU not yet verified.</small></span></div>
    <p class="note">An approved pinned image and successful isolated boot test are required before testing or hosting.</p>
   </article>
  </template>
 </section>
</template>
<style scoped>
.vm-settings-heading{display:flex;justify-content:space-between;align-items:start;gap:8px}
.vm-settings-heading h2{margin:0}.vm-settings-heading p{margin:4px 0 8px}
.vm-allocation{display:grid;grid-template-columns:minmax(92px,1fr) minmax(130px,1.6fr) minmax(100px,1fr);align-items:center;gap:0 8px;border:1px solid var(--line);border-radius:var(--ui-radius);padding:8px}
.vm-allocation>*{min-width:0;margin:0;padding:7px 4px;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.vm-allocation>strong{font-size:var(--ui-label);align-self:stretch}
.vm-allocation small{display:block;color:var(--muted)}
.vm-allocation input[type=number]{width:100%;min-width:0}
.vm-check{display:flex;align-items:center;gap:6px}
.vm-settings .runtime-mode{margin-top:12px}
@media(max-width:420px){.vm-allocation{grid-template-columns:minmax(75px,1fr) minmax(90px,1.2fr) minmax(80px,1fr);gap:0 3px;padding:5px}}
</style>
