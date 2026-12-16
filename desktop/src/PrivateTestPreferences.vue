<script setup>
import { onMounted, ref } from 'vue';
import { privateTests, readPrivateTests, setPrivateTest } from './private-test-preferences.js';
const choices=ref(null), failed=ref(false), notice=ref('');
onMounted(()=>{
 try {choices.value=readPrivateTests(window.localStorage);}
 catch {failed.value=true;}
});
function update(id, event){
 try {
  choices.value=setPrivateTest(window.localStorage,id,event.target.checked);
  notice.value='Private test preference saved on this device.';
 } catch {
  event.target.checked=false; choices.value=null; failed.value=true; notice.value='';
 }
}
</script>
<template>
 <details class="private-test-preferences">
  <summary><strong>Local private test preferences</strong></summary>
  <p class="note">These exact samples passed offline checks. Selecting one saves only a preference on this device. It does not run a test, change your Kamaji agreement, or accept jobs.</p>
  <fieldset :disabled="!choices||failed">
   <legend class="sr-only">Offline-verified private test scopes</legend>
   <div v-for="item in privateTests" :key="item.id" class="row">
    <label><input type="checkbox" :checked="choices?.[item.id]===true" :aria-describedby="'private-scope-'+item.id" @change="update(item.id,$event)"> <strong>{{item.label}}</strong></label>
    <small :id="'private-scope-'+item.id" class="item-sub">{{item.scope}}</small>
   </div>
  </fieldset>
  <p v-if="failed" class="note" role="alert">Could not verify local test preferences. These selections are disabled.</p>
  <p v-else-if="notice" class="note" role="status">{{notice}}</p>
 </details>
</template>
<style scoped>
.private-test-preferences{margin:8px 0 0}
.private-test-preferences fieldset{min-width:0;border:0;padding:0;margin:0}
.private-test-preferences .row{min-height:30px;gap:4px 8px;flex-wrap:wrap}
.private-test-preferences .item-sub{margin:0}
</style>
