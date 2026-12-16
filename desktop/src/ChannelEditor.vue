<script setup>
import {computed,ref,watch} from 'vue';
import {MAX_CHANNELS,validateChannels} from './channel-settings.js';
const props=defineProps({rows:{type:Array,required:true},persist:Function,facts:Function,lock:{type:String,default:''}});
const writable=computed(()=>!!props.persist&&!props.lock);
const dialog=ref(null), addButton=ref(null), mode=ref('add'), selected=ref(null), error=ref('');
const draft=ref({name:'',service:'',url:''});
const title=computed(()=>({add:'Add channel',edit:'Edit channel',delete:'Delete channel'})[mode.value]);
let opener=null;
function open(action,event,index=null){
 const row=props.rows[index];
 if(!writable.value||dialog.value?.open||action==='add'&&props.rows.length>=MAX_CHANNELS||action!=='add'&&!row)return;
 mode.value=action;selected.value=index;error.value='';opener=event.currentTarget;
 draft.value=row?{...row}:{name:'',service:'',url:''};
 dialog.value?.showModal();
}
function close(){dialog.value?.close();}
watch(writable,allowed=>{if(!allowed&&dialog.value?.open)close();});
function restore(){
 const target=opener?.isConnected&&!opener.disabled?opener:addButton.value;
 opener=null;selected.value=null;error.value='';
 target?.focus();
}
function commit(){
 if(!dialog.value?.open||!writable.value)return;
 const rows=props.rows.map(row=>({...row}));
 if(mode.value==='delete'){
  if(!rows[selected.value])return close();
  rows.splice(selected.value,1);
  updateRows(rows);
 }else{
  if(mode.value==='add')rows.push(draft.value);
  else if(rows[selected.value])rows[selected.value]=draft.value;
  else return close();
  updateRows(rows);
 }
}
function updateRows(rows){
 try{
  const cleaned=validateChannels(rows);
  if(!writable.value||!props.persist(cleaned)){error.value='Could not save the service channels on this device.';return;}
  close();
 }catch(e){error.value=e.message;}
}
</script>
<template>
<fieldset class="channel-editor">
 <legend>Service channels</legend>
 <p class="note" role="status">{{props.lock||'Changes save on confirmation without publishing routes.'}}</p>
 <div class="channel-grid-toolbar"><div class="channel-grid-selection"><slot /><strong>{{props.rows.length}} {{props.rows.length===1?'channel':'channels'}}</strong></div><button ref="addButton" type="button" class="secondary" :disabled="!writable||props.rows.length>=MAX_CHANNELS" @click="open('add',$event)">Add channel</button></div>
 <div class="channel-grid-scroll" tabindex="0" role="region" aria-label="Service channel grid">
  <table class="channel-grid">
   <thead><tr><th scope="col">Channel</th><th scope="col">Edit</th><th scope="col">Delete</th></tr></thead>
   <tbody>
    <tr v-if="!props.rows.length"><td colspan="3">No channels on this connection yet.</td></tr>
    <tr v-for="(channel,i) in props.rows" :key="channel.service+' '+channel.url">
     <td><strong>{{channel.name}}</strong><small>{{channel.service}}</small><small>{{channel.url}}</small><small v-for="line in props.facts?.(channel) ?? []" :key="line">{{line}}</small></td>
     <td><button type="button" class="secondary" :disabled="!writable" :aria-label="'Edit channel '+channel.name" @click="open('edit',$event,i)">Edit</button></td>
     <td><button type="button" class="secondary danger" :disabled="!writable" :aria-label="'Delete channel '+channel.name" @click="open('delete',$event,i)">Delete</button></td>
    </tr>
   </tbody>
  </table>
 </div>
 <Teleport to="body">
  <dialog ref="dialog" class="worker-modal" aria-labelledby="channel-modal-title" @close="restore">
   <form @submit.prevent="commit">
    <h3 id="channel-modal-title">{{title}}</h3>
    <template v-if="mode==='delete'">
     <p>Delete <strong>{{draft.name}}</strong> from this connection? This saves the updated channel list.</p>
    </template>
    <div v-else class="channel-modal-fields">
     <label><span>Channel name</span><input v-model="draft.name" maxlength="64" required></label>
     <label><span>Service ID</span><input v-model="draft.service" list="known-channel-services" maxlength="64" placeholder="e.g. voice-call" required></label>
     <label><span>Public HTTPS URL</span><input v-model="draft.url" type="url" maxlength="512" placeholder="https://voice.example.com/voice/" required></label>
    </div>
    <p v-if="error" role="alert">{{error}}</p>
    <div class="actions"><button type="button" class="secondary" autofocus @click="close">Cancel</button><button type="submit" :disabled="!writable" :class="{danger:mode==='delete'}">{{mode==='delete'?'Delete channel':mode==='add'?'Save':'Update'}}</button></div>
   </form>
  </dialog>
 </Teleport>
</fieldset>
</template>
<style scoped>
.channel-editor{min-width:0}
.channel-grid-toolbar{display:flex;justify-content:space-between;align-items:center;gap:6px;margin:6px 0}
.channel-grid-selection{display:flex;align-items:center;flex-wrap:wrap;gap:6px;min-width:0}
.channel-grid-scroll{height:160px;max-height:160px;overflow:auto;overscroll-behavior:contain;border:1px solid var(--line);border-radius:4px}
.channel-grid{width:100%;table-layout:fixed;border-collapse:separate;border-spacing:0}
.channel-grid th,.channel-grid td{text-align:left;padding:4px 6px;vertical-align:top;border-bottom:1px solid var(--line)}
.channel-grid th{position:sticky;top:0;background:var(--white);font-size:10px}
.channel-grid th:nth-child(2){width:50px}
.channel-grid th:nth-child(3){width:62px}
.channel-grid td:first-child{overflow-wrap:anywhere}
.channel-grid td small{display:block;color:var(--muted);font-size:10px}
.channel-grid button{padding-inline:5px}
.channel-modal-fields{display:grid;gap:8px}
.channel-modal-fields label{display:grid;gap:4px}
.channel-modal-fields input{width:100%;min-width:0}
</style>
