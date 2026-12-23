// Convert raw /proc and /sys counters into session graphs. No network activity or guessed data.
const nonneg = n => Number.isSafeInteger(n) && n >= 0;
const pair = p => Array.isArray(p) && p.length === 2 && p.every(nonneg) && p[0] <= p[1];
const network = rows => {
  if (!Array.isArray(rows) || !rows.length || rows.length > 32) return null;
  const map=new Map;
  for(const r of rows){
    if(!Array.isArray(r)||r.length!==3||typeof r[0]!=='string'||! /^[a-zA-Z0-9._-]{1,20}$/.test(r[0])||!nonneg(r[1])||!nonneg(r[2])||map.has(r[0]))return null;
    map.set(r[0],[r[1],r[2]]);
  }
  return map;
};
function deltaRates(before,next,sec){
  if(!before||!next||before.size!==next.size)return [null,null];
  let rx=0,tx=0;
  for(const [name,now] of next){
    const old=before.get(name);
    if(!old||now[0]<old[0]||now[1]<old[1])return [null,null];
    rx+=now[0]-old[0];tx+=now[1]-old[1];
  }
  return [rx*8/sec,tx*8/sec];
}
export function createTelemetrySeries(clock=()=>performance.now()){
  let before=null, points=[], observed=null;
  function accept(snapshot){
    const raw=snapshot?.host_telemetry;
    if(!raw || raw.schema!==1 || !nonneg(raw.boot_epoch) || raw.boot_epoch===0 || !nonneg(raw.uptime_ms)){
      before=null;points=[];observed=null;return snapshot;
    }
    const current={boot:raw.boot_epoch,ms:raw.uptime_ms,cpu:pair(raw.cpu_ticks)?raw.cpu_ticks:null,
      memory:pair(raw.memory_bytes)&&raw.memory_bytes[1]>0?raw.memory_bytes:null,net:network(raw.network_bytes)};
    if(before && (current.boot!==before.boot || current.ms<before.ms)){before=null;points=[];}
    const elapsed=before?(current.ms-before.ms)/1000:0;
    const later=elapsed>0 && elapsed<=15;
    let cpu=null,rx=null,tx=null;
    if(later && current.cpu && before.cpu){
      const work=current.cpu[0]-before.cpu[0], total=current.cpu[1]-before.cpu[1];
      if(work>=0&&total>0&&work<=total)cpu=100*work/total;
    }
    if(later)[rx,tx]=deltaRates(before.net,current.net,elapsed);
    const latest={cpu_percent:cpu,memory_used_bytes:current.memory?.[0]??null,memory_total_bytes:current.memory?.[1]??null,receive_bps:rx,send_bps:tx};
    // A positive Kamaji acknowledgement is evidence of connectivity to Kamaji, not a generic speed test.
    if(snapshot?.kamaji_checkin?.state==='checking'){latest.internet='connected';latest.internet_source='kamaji_checkin';}
    if(!before || current.ms>before.ms){
      before=current;
      points=[...points.filter(p=>current.ms-p.ms<=900000),{ms:current.ms,latest}].slice(-181);
      observed=clock();
    }
    const last=points.at(-1);if(!last)return snapshot;
    return {...snapshot,system_indicators:{sample_age_seconds:Math.max(0,(clock()-observed)/1000),latest:last.latest,trend:points.map(p=>[(last.ms-p.ms)/1000,p.latest])}};
  }
  function age(snapshot){
    if(observed===null||!snapshot?.system_indicators)return snapshot;
    return {...snapshot,system_indicators:{...snapshot.system_indicators,sample_age_seconds:Math.max(0,(clock()-observed)/1000)}};
  }
  return {accept,age};
}
