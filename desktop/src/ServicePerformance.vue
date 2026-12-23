<script setup>
import {computed,ref,watch,nextTick} from 'vue';
import GridToolbar from './GridToolbar.vue';import GridFooter from './GridFooter.vue';import StandardGrid from './StandardGrid.vue';
const props=defineProps({runs:{type:Array,default:null},catalog:{type:Array,default:()=>[]}});
const scope=ref('customer'), query=ref(''), active=ref(''),sort=ref('runs'),dialog=ref(null);
let opener=null;
async function showDetails(group,event){active.value=group.id;opener=event.currentTarget;await nextTick();dialog.value?.showModal();}
function closed(){active.value='';const el=opener;opener=null;if(el?.isConnected)el.focus();}
const serverReceipts=computed(()=>props.runs!==null&&props.runs.every(r=>r.source==="kamaji_receipt"));
const scopes={customer:'Customer',private:'Private pilot',local:'Local self-test'};
const outcomes={received:'Received',declined:'Declined',started:'Started; no finish recorded',finished:'Finished; not acknowledged',acknowledged:'Succeeded',passed:'Passed locally',failed:'Failed',delivery_failed:'Delivery failed',expired:'Timed out',cancelled:'Cancelled'};
const success=r=>['acknowledged','passed'].includes(r.outcome);
const failed=r=>['failed','delivery_failed','expired'].includes(r.outcome);
const countable=r=>Boolean(r.started_at);
const known=n=>Number.isFinite(n)&&n>=0;
const ms=n=>known(n)?n.toLocaleString()+' ms':'Not measured';
function bytes(n){
 if(!known(n))return 'Not measured';
 for(const [scale,unit] of [[1073741824,'GiB'],[1048576,'MiB'],[1024,'KiB']])if(n>=scale)return (n/scale).toLocaleString(undefined,{maximumFractionDigits:2})+' '+unit;
 return n.toLocaleString()+' B';
}
const formatStamp=s=>s?s.replace('T',' ').replace('Z',' UTC'):'Not recorded';
const percentile=(xs,p)=>xs.length?xs[Math.ceil(p*xs.length)-1]:null;
function measured(records, key, peak=false){
 const vals=records.map(r=>r.metrics?.[key]).filter(known);
 if(!vals.length)return {value:null,partial:false};
 return {value:peak?Math.max(...vals):vals.reduce((a,b)=>a+b,0),partial:vals.length!==records.length};
}
function stamp(r){return r.started_at??r.received_at??r.last_event_at??'';}
function spark(durations){
 const samples=durations.filter(known);
 if(samples.length<2)return '';
 const max=Math.max(...samples,1);
 return samples.map((x,i)=>(i*70/(samples.length-1)).toFixed(1)+','+(24-22*x/max).toFixed(1)).join(' ');
}
const groups=computed(()=>{
 const byId=new Map();
 if(scope.value==='customer')for(const row of props.catalog)byId.set(row.id,{id:row.id,label:row.label??row.id,records:[]});
 for(const run of props.runs??[]){
  if(run.scope!==scope.value)continue;
  if(!byId.has(run.service_id))byId.set(run.service_id,{id:run.service_id,label:run.label??run.service_id,records:[]});
  byId.get(run.service_id).records.push(run);
 }
 const text=query.value.trim().toLowerCase();
 return [...byId.values()].filter(g=>!text||g.label.toLowerCase().includes(text)||g.id.toLowerCase().includes(text)).map(g=>{
  const starts=g.records.filter(countable);
  const timed=starts.map(r=>serverReceipts.value?r.metrics?.receipt_elapsed_ms:r.metrics?.execution_ms).filter(known);
  const series=spark(timed.slice(0,16).reverse());
  timed.sort((a,b)=>a-b);
  return {...g,total:starts.length,good:starts.filter(success).length,bad:starts.filter(failed).length,
   p50:percentile(timed,0.50),p95:percentile(timed,0.95),series,
   rx:measured(starts,'received_bytes'),tx:measured(starts,'sent_bytes'),
   ram:measured(starts,'peak_ram_bytes',true),cpu:measured(starts,'cpu_ms')};
 }).sort((a,b)=>sort.value==='name'?a.label.localeCompare(b.label):sort.value==='latency'?(b.p95??-1)-(a.p95??-1)||a.label.localeCompare(b.label):b.total-a.total||a.label.localeCompare(b.label));
});
const detail=computed(()=>groups.value.find(g=>g.id===active.value));
watch(scope,()=>{dialog.value?.close();});
watch(detail,value=>{if(!value&&dialog.value?.open)dialog.value.close();});
const sumText=(item,fmt)=>fmt(item.value)+(item.partial?' (partial)':'');
</script>

<template>
<section class="performance-panel" aria-label="Service performance">
  <GridToolbar label="Filter service performance">
   <label><span>Run type</span><select v-model="scope"><option v-for="(label,key) in scopes" :key="key" :value="key">{{label}}</option></select></label>
   <label class="search-field"><span>Search service</span><input v-model="query" type="search" maxlength="100" placeholder="Name or service ID"></label><label><span>Sort by</span><select v-model="sort"><option value="runs">Run count</option><option value="name">Service name</option><option value="latency">P95 latency</option></select></label><template #actions><button v-if="query||scope!=='customer'||sort!=='runs'" type="button" class="secondary" @click="query='';scope='customer';sort='runs'">Clear</button></template>
  </GridToolbar>
  <p class="note" v-if="runs===null">Run history is unavailable. Counts cannot be verified.</p>
  <p class="note" v-else>{{serverReceipts?"Last 40 Kamaji ledger records at most.":"Last 200 recorded jobs at most."}} {{scope==='customer'?'Customer counts exclude private work and self-tests.':'These runs are not evidence of customer hosting eligibility.'}}</p>
  <StandardGrid class="performance-list" label="Service run counts">
   <table>
    <thead><tr><th scope="col">Service</th><th scope="col">Runs / outcomes</th><th scope="col">{{serverReceipts?"Claim → finish / P95":"Median / P95"}}</th><th scope="col">Received / Sent</th><th scope="col">Cost</th></tr></thead>
    <tbody><tr v-if="!groups.length"><td colspan="5">No services match this view.</td></tr><tr v-for="g in groups" :key="g.id">
     <th scope="row"><button class="secondary" type="button" @click="showDetails(g,$event)">{{g.label}}</button></th>
     <td><strong>{{runs===null?'Unknown':g.total}}</strong><template v-if="g.total"><small>{{g.good}} ok · {{g.bad}} failed</small><svg viewBox="0 0 100 5" aria-hidden="true" class="outcome-graph"><rect width="100" height="5" fill="#deebf4"/><rect :width="100*g.good/g.total" height="5" fill="#19765a"/><rect :x="100*g.good/g.total" :width="100*g.bad/g.total" height="5" fill="#b3343b"/></svg></template></td>
     <td><span v-if="g.p50===null">Not measured</span><template v-else><span>{{ms(g.p50)}}</span><small>{{ms(g.p95)}}</small></template><svg v-if="g.series" viewBox="0 0 70 26" role="img" :aria-label="'Recent measured latency trend for '+g.label" class="latency-graph"><polyline :points="g.series" fill="none" stroke="#275884" stroke-width="2"/></svg></td>
     <td><span v-if="g.rx.value===null&&g.tx.value===null">Not measured</span><template v-else><span>{{sumText(g.rx,bytes)}}</span><small>{{sumText(g.tx,bytes)}}</small></template></td>
     <td><span v-if="g.ram.value===null&&g.cpu.value===null">Not measured</span><template v-else><span>RAM {{sumText(g.ram,bytes)}}</span><small>CPU {{sumText(g.cpu,ms)}}</small></template></td>
    </tr></tbody>
   </table>
  </StandardGrid>
  <GridFooter label="Performance record count">{{groups.length}} services · {{runs===null?'History not verified':'Recorded runs'}}</GridFooter>
  <Teleport to="body"><dialog ref="dialog" class="record-modal" aria-labelledby="performance-detail-title" @close="closed"><header><h3 id="performance-detail-title">{{detail?.label??'Service runs'}}</h3><button type="button" class="secondary" @click="dialog.close()">Close</button></header><div v-if="detail" class="record-modal-body">
  <p class="note" v-if="!detail.records.length">No local entries for this service in this view.</p>
  <div v-else class="performance-runs" aria-label="Recorded service runs">
   <article v-for="r in detail.records" :key="r.job_id" class="performance-run">
    <div class="performance-run-head"><strong>{{outcomes[r.outcome]??'Status unavailable'}}</strong><span>{{formatStamp(stamp(r))}}</span></div>
    <small>Job {{r.job_id}} <span v-if="r.runtime">{{r.runtime}} · </span>· {{r.attempts==null?"Attempts not recorded":r.attempts+" recorded "+(r.attempts===1?"attempt":"attempts")}}</small>
    <dl>
     <div><dt>{{serverReceipts?"Kamaji queued":"Received at"}}</dt><dd>{{formatStamp(serverReceipts?r.queued_at:r.received_at)}}</dd></div>
     <div><dt>{{serverReceipts?"Claimed at":"Started at"}}</dt><dd>{{formatStamp(r.started_at)}}</dd></div>
     <div><dt>Finished at</dt><dd>{{formatStamp(r.finished_at)}}</dd></div>
     <div><dt>Acknowledged at</dt><dd>{{formatStamp(r.acknowledged_at)}}</dd></div>
     <div><dt>{{serverReceipts?"Claim → finish":"Execution"}}</dt><dd>{{ms(serverReceipts?r.metrics?.receipt_elapsed_ms:r.metrics?.execution_ms)}}</dd></div>
     <div><dt>Delivery</dt><dd>{{ms(r.metrics?.delivery_ms)}}</dd></div>
     <div><dt>Received / sent</dt><dd>{{bytes(r.metrics?.received_bytes)}} / {{bytes(r.metrics?.sent_bytes)}}</dd></div>
     <div><dt>Peak RAM / CPU</dt><dd>{{bytes(r.metrics?.peak_ram_bytes)}} / {{ms(r.metrics?.cpu_ms)}}</dd></div>
    </dl>
   </article>
  </div></div><footer><span class="note">Verified records only</span><button class="secondary" type="button" @click="dialog.close()">Done</button></footer></dialog></Teleport>
 <p class="note performance-foot">{{serverReceipts?"Server timestamps have one-second precision. Claim-to-finish is not CPU execution time. Bytes, RAM and CPU remain unknown unless separately measured.":"Bytes count job/result JSON, not network overhead. CPU is execution-thread time; shared-process RAM is not attributed."}}</p>
</section>
</template>

<style scoped>
.performance-panel{min-height:0;min-width:0;flex:1 1 0;display:flex;flex-direction:column}
.performance-foot{margin:4px 0 0;flex-shrink:0}
.performance-list small,.performance-run small{display:block;font-size:var(--ui-note);color:var(--muted)}
.outcome-graph,.latency-graph{display:block;width:66px;height:8px;margin-top:3px}
.latency-graph{height:17px}
.performance-run{padding:7px 2px;border-bottom:1px solid #dbe5ef;font-size:var(--ui-body)}
.performance-run-head{display:flex;flex-wrap:wrap;justify-content:space-between;gap:3px 12px}
.performance-run dl{margin:4px 0 0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 8px}
.performance-run dl div{min-width:0}
.performance-run dt{font-weight:600}
.performance-run dd{margin:0;overflow-wrap:anywhere;color:var(--muted)}
@media (max-width: 500px) {

  .performance-list table { table-layout: fixed; overflow-wrap: anywhere; }
  .performance-list th, .performance-list td { padding-inline: 2px; }
  .performance-list button { min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
  .performance-list svg { max-width: 100%; }
}
</style>
