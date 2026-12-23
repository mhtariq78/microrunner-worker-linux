<script setup>
import {computed} from 'vue';
import {serviceLaneDetails} from './service-lane-details.js';
const props=defineProps({row:{type:Object,required:true},runtime:Object,loading:Boolean});
const explain=computed(()=>serviceLaneDetails(props.row,props.runtime));
</script>
<template>
 <section class="service-lane-details" aria-label="Why unavailable?">
  <h3>Why unavailable?</h3>
  <p v-if="row.kamaji_hold" class="note"><strong>Kamaji:</strong> {{row.kamaji_hold}}</p>
  <p v-if="loading&&!runtime" class="note" role="status">Checking locally available evidence…</p>
  <p class="note">This explains local readiness and agreement requirements. It does not confirm job dispatch.</p>
  <dl>
   <template v-for="lane of explain" :key="lane.key">
    <dt>{{lane.label}}</dt>
    <dd><ul><li v-for="detail of lane.details" :key="detail">{{detail}}</li></ul></dd>
   </template>
  </dl>
 </section>
</template>
<style scoped>
.service-lane-details{margin-top:2px}
.service-lane-details summary{font-size:11px;padding-block:4px}
.service-lane-details dl{margin:4px 0 6px}
.service-lane-details dt{font-weight:650;margin-top:4px}
.service-lane-details dd{margin-inline-start:0;color:var(--muted)}
.service-lane-details ul{margin:2px 0;padding-inline-start:15px}
</style>
