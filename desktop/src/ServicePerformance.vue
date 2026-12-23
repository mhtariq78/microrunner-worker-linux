<script setup>
import {computed,ref,watch} from 'vue';
const props=defineProps({runs:{type:Array,default:null},catalog:{type:Array,default:()=>[]}});
const scope=ref('customer'), query=ref(''), active=ref('');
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
 }).sort((a,b)=>b.total-a.total||a.label.localeCompare(b.label));
});
const detail=computed(()=>groups.value.find(g=>g.id===active.value));
watch(scope,()=>{active.value='';});
const sumText=(item,fmt)=>fmt(item.value)+(item.partial?' (partial)':'');
</script>

<template>
<section class="performance-panel" aria-label="Service performance">
 <template v-if="!detail">
  <div class="performance-controls">
   <label><span>Run type</span><select v-model="scope"><option v-for="(label,key) in scopes" :key="key" :value="key">{{label}}</option></select></label>
   <label><span>Search Service</span><input v-model="query" type="search" maxlength="100" placeholder="Name or service ID"></label>
  </div>
  <p class="note" v-if="runs===null">Run history is unavailable. Counts cannot be verified.</p>
  <p class="note" v-else>{{serverReceipts?"Last 40 Kamaji ledger records at most.":"Last 200 recorded jobs at most."}} {{scope==='customer'?'Customer counts exclude private work and self-tests.':'These runs are not evidence of customer hosting eligibility.'}}</p>
  <p class="note" v-if="!groups.length">No services match this view.</p>
  <div v-else class="data-list performance-list" tabindex="0" aria-label="Service run counts">
   <table>
    <thead><tr><th scope="col">Service</th><th scope="col">Runs / outcomes</th><th scope="col">{{serverReceipts?"Claim → finish / P95":"Median / P95"}}</th><th scope="col">Received / Sent</th><th scope="col">Cost</th></tr></thead>
    <tbody><tr v-for="g in groups" :key="g.id">
     <th scope="row"><button class="secondary" type="button" @click="active=g.id">{{g.label}}</button></th>
     <td><strong>{{runs===null?'Unknown':g.total}}</strong><template v-if="g.total"><small>{{g.good}} ok · {{g.bad}} failed</small><svg viewBox="0 0 100 5" aria-hidden="true" class="outcome-graph"><rect width="100" height="5" fill="#deebf4"/><rect :width="100*g.good/g.total" height="5" fill="#19765a"/><rect :x="100*g.good/g.total" :width="100*g.bad/g.total" height="5" fill="#b3343b"/></svg></template></td>
     <td><span v-if="g.p50===null">Not measured</span><template v-else><span>{{ms(g.p50)}}</span><small>{{ms(g.p95)}}</small></template><svg v-if="g.series" viewBox="0 0 70 26" role="img" :aria-label="'Recent measured latency trend for '+g.label" class="latency-graph"><polyline :points="g.series" fill="none" stroke="#275884" stroke-width="2"/></svg></td>
     <td><span v-if="g.rx.value===null&&g.tx.value===null">Not measured</span><template v-else><span>{{sumText(g.rx,bytes)}}</span><small>{{sumText(g.tx,bytes)}}</small></template></td>
     <td><span v-if="g.ram.value===null&&g.cpu.value===null">Not measured</span><template v-else><span>RAM {{sumText(g.ram,bytes)}}</span><small>CPU {{sumText(g.cpu,ms)}}</small></template></td>
    </tr></tbody>
   </table>
  </div>
 </template>
 <template v-else>
  <div class="performance-drill"><button class="secondary" type="button" @click="active=''">Back to services</button><strong>{{detail.label}}</strong></div>
  <p class="note" v-if="!detail.records.length">No local entries for this service in this view.</p>
  <div v-else class="data-list performance-runs" tabindex="0" aria-label="Recorded service runs">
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
  </div>
 </template>
 <p class="note performance-foot">{{serverReceipts?"Server timestamps have one-second precision. Claim-to-finish is not CPU execution time. Bytes, RAM and CPU remain unknown unless separately measured.":"Bytes count job/result JSON, not network overhead. CPU is execution-thread time; shared-process RAM is not attributed."}}</p>
</section>
</template>

<style scoped>
.performance-panel{min-height:0;min-width:0;flex:1 1 0;display:flex;flex-direction:column}
.performance-controls,.performance-drill{display:flex;align-items:end;gap:8px;margin:0 0 6px;flex-shrink:0}
.performance-controls label:first-child{flex:0 1 150px}
.performance-controls label:last-child{min-width:0;flex:1 1 160px}
.performance-controls select{width:100%}
.performance-drill{align-items:center}
.performance-foot{margin:4px 0 0;flex-shrink:0}
.performance-list table{width:100%;border-collapse:separate;border-spacing:0;font-size:12px;color:var(--ink)}
.performance-list th,.performance-list td{text-align:left;vertical-align:top;padding:5px 6px;border-bottom:1px solid #dbe5ef}
.performance-list thead th{position:sticky;top:0;background:#f5f6f8;z-index:1}
.performance-list button{text-align:left;white-space:normal;border:0;padding:3px 0;background:transparent;text-decoration:underline;min-height:0;min-width:94px;color:#204b72;font-weight:600}
.performance-list small,.performance-run small{display:block;font-size:inherit;color:var(--muted)}
.outcome-graph,.latency-graph{display:block;width:66px;height:8px;margin-top:3px}
.latency-graph{height:17px}
.performance-run{padding:7px 2px;border-bottom:1px solid #dbe5ef;font-size:12px}
.performance-run-head{display:flex;flex-wrap:wrap;justify-content:space-between;gap:3px 12px}
.performance-run dl{margin:4px 0 0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 8px}
.performance-run dl div{min-width:0}
.performance-run dt{font-weight:600}
.performance-run dd{margin:0;overflow-wrap:anywhere;color:var(--muted)}
@media (max-width: 500px) {
  .performance-controls { flex-wrap: wrap; }
  .performance-list table { table-layout: fixed; overflow-wrap: anywhere; }
  .performance-list th, .performance-list td { padding-inline: 2px; }
  .performance-list button { min-width: 0; max-width: 100%; overflow-wrap: anywhere; }
  .performance-list svg { max-width: 100%; }
}
</style>
