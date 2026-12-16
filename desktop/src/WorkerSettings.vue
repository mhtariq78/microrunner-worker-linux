
<script setup>
import {computed,onMounted,onUnmounted,ref,watch} from 'vue';
const props=defineProps({snapshot:{type:Function,required:true},execute:{type:Function,required:true},channelExport:{type:Function,required:true}});
const emit=defineEmits(['opened']);
const fields=[['worker_name','Worker display name',96],['operator_name','Operator name',96],['email','Operator email',254],
 ['phone','Contact number',48],['city','City',80],['country','Country',80],['site','Site label',96],['address','Address',400]];
const current=ref(null),draft=ref({}),busy=ref(false),error=ref(''),dirty=ref(false);
const last=computed(()=>current.value?.last_saved?new Date(current.value.last_saved*1000).toLocaleString():'Not saved to file yet');
let timer=null;
function loadProfile(doc){draft.value={...doc.profile};dirty.value=false}
function edited(){
 dirty.value=true;clearTimeout(timer);
 timer=setTimeout(()=>{if(!busy.value)void run({action:'update'},false)},350);
}
function captureDraft(){
 const saved=current.value?.doc?.tunnels??[];
 const active=props.channelExport();
 const all=new Map(saved.map(x=>[x.provider+' '+x.endpoint,x]));
 for(const x of active)all.set(x.provider+' '+x.endpoint,x);
 return {version:1,profile:Object.fromEntries(fields.map(([key])=>[key,String(draft.value[key]??'').trim()])),tunnels:[...all.values()]};
}
async function storeDraft(){
 current.value=await props.execute({action:'update',doc:captureDraft()});
 dirty.value=false;
}
async function run(command,flush=true){
 if(busy.value)return;
 clearTimeout(timer);busy.value=true;error.value='';
 try {
  if(command.action==='update'){await storeDraft();return}
  if(command.action==='save'){
   current.value=await props.execute(dirty.value?{action:'save',doc:captureDraft()}:command);
   dirty.value=false;
   return;
  }
  if(flush&&dirty.value&&command.action!=='open')await storeDraft();
  const previous=current.value;
  current.value=await props.execute(command);
  if(command.action==='open'&&(current.value.path!==previous?.path||JSON.stringify(current.value.doc)!==JSON.stringify(previous?.doc))){
   loadProfile(current.value.doc);emit('opened',current.value.doc);
  }
 } catch(e){error.value=String(e?.message??e)}
 finally{busy.value=false}
}
onMounted(async()=>{try{current.value=await props.snapshot();loadProfile(current.value.doc)}catch(e){error.value=String(e?.message??e)}});
onUnmounted(()=>{clearTimeout(timer);if(dirty.value&&!busy.value) void storeDraft().catch(()=>{});});
watch(()=>JSON.stringify(props.channelExport()),()=>{if(current.value&&!busy.value)edited()});
</script>

<template>
 <h2>Worker profile</h2>
 <form v-if="current" id="worker-settings-profile" class="fields" @submit.prevent="run({action:'save'})">
  <label v-for="[key,label,max] in fields" :key="key"><span>{{label}}</span>
   <input v-model="draft[key]" :maxlength="max" :type="key==='email'?'email':'text'" :disabled="busy" @input="edited">
  </label>
 </form>
 <p class="note" role="status">{{busy?"Saving changes...":dirty?"Changes pending":current?"Profile saved on this device":"Profile not loaded"}}</p>
 <section class="settings-file" aria-labelledby="settings-file-heading">
  <h3 id="settings-file-heading">Settings file</h3>
  <p class="note">Includes the profile and channel definitions, but not registration credentials or tunnel tokens.</p>
  <div class="row"><strong>Active file</strong><span>{{current?.path||'Private device storage only'}}</span></div>
  <div class="row"><strong>Last saved to file</strong><span>{{last}}</span></div>
  <div class="actions settings-toolbar">
   <button type="submit" form="worker-settings-profile" :disabled="busy||!current">Save</button>
   <button type="button" class="secondary" :disabled="busy||!current" @click="run({action:'open'})">Open file…</button>
   <label class="choice"><input type="checkbox" :disabled="busy||!current?.path" :checked="current?.autosave" @change="run({action:'autosave',enabled:$event.target.checked})"> Autosave to this file</label>
  </div>
 </section>
 <p v-if="error||current?.warning" role="status" class="note">{{error||current?.warning}}</p>
</template>
<style scoped>.settings-file{border-top:1px solid var(--line);margin-top:16px;padding-top:12px}.settings-toolbar{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}</style>
