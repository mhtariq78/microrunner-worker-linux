<script setup>
import {computed,nextTick,ref,watch} from 'vue';
import {MAX_CHANNELS,validateChannels} from './channel-settings.js';
import GridToolbar from './GridToolbar.vue';
import StandardGrid from './StandardGrid.vue';
const props=defineProps({profile:Object,rows:{type:Array,required:true},persist:Function,facts:Function,revision:Number,lock:{type:String,default:''}});
const writable=computed(()=>!!props.profile&&!!props.persist&&!props.lock);
const dialog=ref(null),addButton=ref(null),searchBox=ref(null),nameInput=ref(null),mode=ref('list'),selected=ref(null),error=ref(''),search=ref(''),sort=ref('asc');
const draft=ref({name:'',service:'',url:''});
const title=computed(()=>mode.value==='list'?'Service channels':({add:'Add channel',edit:'Edit channel',delete:'Delete channel'})[mode.value]);
const entries=computed(()=>props.rows.map((row,index)=>({row,index})).filter(({row})=>[row.name,row.service,row.url].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())).sort((a,b)=>(sort.value==='asc'?1:-1)*a.row.name.localeCompare(b.row.name)));
const saving=ref(false);
let opener=null,recordOpener=null,original=null,originalId=null,expectedRevision=null;
function open(trigger){
 if(!props.profile||dialog.value?.open)return;
 mode.value='list';selected.value=null;error.value='';search.value='';opener=trigger;
 originalId=props.profile.id;dialog.value?.showModal();nextTick(()=>searchBox.value?.focus());
}
function close(){dialog.value?.close();}
function restore(){const target=opener;opener=null;originalId=null;original=null;recordOpener=null;mode.value='list';selected.value=null;error.value='';if(target?.isConnected)target.focus();}
function edit(action,event,index=null){
 const row=props.rows[index];
 if(!writable.value||action==='add'&&props.rows.length>=MAX_CHANNELS||action!=='add'&&!row)return;
 recordOpener=event.currentTarget;mode.value=action;selected.value=index;error.value='';
 original=JSON.stringify(props.rows);expectedRevision=props.revision;draft.value=row?{...row}:{name:'',service:'',url:''};
 nextTick(()=>mode.value!=='delete'&&nameInput.value?.focus());
}
function back(){
 mode.value='list';selected.value=null;error.value='';original=null;
 const target=recordOpener;recordOpener=null;
 nextTick(()=>{if(target?.isConnected&&!target.disabled)target.focus();else addButton.value?.focus()});
}
watch(()=>props.profile?.id,id=>{if(dialog.value?.open&&id!==originalId)close()});
watch(writable,allowed=>{if(!allowed&&mode.value!=='list')back()});
async function commit(){
 if(saving.value||!dialog.value?.open||!writable.value||props.profile?.id!==originalId)return;
 if(original!==JSON.stringify(props.rows)){error.value='Channels changed. Return to the list and review before saving.';return;}
 const rows=props.rows.map(row=>({...row}));
 if(mode.value==='delete'){
  if(!rows[selected.value])return back();
  rows.splice(selected.value,1);
 }else if(mode.value==='add')rows.push(draft.value);
 else if(rows[selected.value])rows[selected.value]=draft.value;
 else return back();
 try{
  const cleaned=validateChannels(rows);
  saving.value=true;
  if(!writable.value||!await props.persist(cleaned,expectedRevision)){error.value='Could not confirm the change. Return to the list and refresh before retrying.';return;}
  if(dialog.value?.open&&props.profile?.id===originalId)back();
 }catch(e){error.value=e.message;}finally{saving.value=false;}
}
function cancel(event){if(saving.value){event.preventDefault();return;}if(mode.value!=='list'){event.preventDefault();back();}}
defineExpose({open,close});
</script>
<template>
 <Teleport to="body">
  <dialog ref="dialog" class="record-modal channel-record-modal" aria-labelledby="channels-title" @close="restore" @cancel="cancel">
   <header><div><h3 id="channels-title">{{title}}</h3><p class="note">{{profile?.description}}</p></div><button type="button" class="secondary" aria-label="Close service channels" :disabled="saving" @click="mode==='list'?close():back()">{{mode==='list'?'Close':'Back'}}</button></header>
   <div class="record-modal-body">
    <template v-if="mode==='list'">
     <p class="note" role="status">{{props.lock||'Changes save on confirmation without publishing routes.'}}</p>
     <GridToolbar label="Filter channels">
      <label class="search-field"><span>Search channels</span><input ref="searchBox" v-model="search" type="search" placeholder="Name, service or URL"></label>
      <template #actions><button ref="addButton" type="button" :disabled="!writable||rows.length>=MAX_CHANNELS" @click="edit('add',$event)">Add channel</button></template>
     </GridToolbar>
     <StandardGrid label="Service channels">
      <table class="standard-grid-table"><thead><tr><th scope="col" :aria-sort="sort==='asc'?'ascending':'descending'"><button type="button" @click="sort=sort==='asc'?'desc':'asc'">Channel {{sort==='asc'?'↑':'↓'}}</button></th><th scope="col" style="width:136px">Actions</th></tr></thead>
       <tbody>
        <tr v-if="!entries.length"><td colspan="2">{{rows.length?'No matching channels.':'No channels on this connection yet.'}}</td></tr>
        <tr v-for="({row,index}) in entries" :key="row.service+' '+row.url">
         <td><strong>{{row.name}}</strong><small class="item-sub">{{row.service}} · {{row.url}}</small><small v-for="line in props.facts?.(row)??[]" :key="line" class="item-sub">{{line}}</small></td>
         <td><div class="grid-actions channel-row-actions"><button type="button" class="secondary" :disabled="!writable" :aria-label="'Edit channel '+row.name" @click="edit('edit',$event,index)">Edit</button><button type="button" class="secondary danger" :disabled="!writable" :aria-label="'Delete channel '+row.name" @click="edit('delete',$event,index)">Delete</button></div></td>
        </tr>
       </tbody>
      </table>
     </StandardGrid>
    </template>
    <form v-else class="modal-form" id="channel-edit-form" @submit.prevent="commit">
     <template v-if="mode==='delete'"><p>Delete <strong>{{draft.name}}</strong> from this connection? This updates the saved channel list.</p></template>
     <template v-else>
      <label><span>Channel name</span><input ref="nameInput" v-model="draft.name" maxlength="64" required></label>
      <label><span>Service ID</span><input v-model="draft.service" list="known-channel-services" maxlength="64" placeholder="e.g. voice-call" required></label>
      <label><span>Public HTTPS URL</span><input v-model="draft.url" type="url" maxlength="512" placeholder="https://voice.example.com/voice/" required></label>
     </template>
     <p v-if="error" role="alert">{{error}}</p>
    </form>
   </div>
   <footer><span class="note">{{mode==='list'?entries.length+' of '+rows.length+' channels':'Changes apply to this profile only.'}}</span>
    <div class="grid-actions"><template v-if="mode==='list'"><button type="button" class="secondary" @click="close">Done</button></template><template v-else><button type="button" class="secondary" :disabled="saving" @click="back">Cancel</button><button type="submit" form="channel-edit-form" :disabled="!writable||saving" :class="{danger:mode==='delete'}">{{mode==='delete'?'Delete channel':'Save'}}</button></template></div>
   </footer>
  </dialog>
 </Teleport>
</template>
<style scoped>
.channel-row-actions{justify-content:flex-end;gap:4px}.channel-row-actions button{min-width:0;padding-inline:7px}
.channel-record-modal .note{margin:3px 0}
</style>
