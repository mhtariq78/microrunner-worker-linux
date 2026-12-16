import {CALL_ROUTES} from './call-routes.js';

const prefix='microrunner:tunnel:channels:v1:';
export const MAX_CHANNELS=16;
const knownUrl=route=>'https://'+route.host+route.path;

export function validateChannels(rows) {
  if(!Array.isArray(rows)||rows.length>MAX_CHANNELS) throw new Error('Save up to 16 service channels.');
  const seen=new Set();
  return rows.map((row,i)=>{
    const name=String(row?.name??'').trim(), service=String(row?.service??'').trim().toLowerCase();
    const raw=String(row?.url??'').trim();
    let url;
    if(!name||name.length>64||/[\u0000-\u001f\u007f]/.test(name)) throw new Error('Enter a display name for channel '+(i+1)+'.');
    if(!/^[a-z0-9][a-z0-9_-]{0,63}$/.test(service)) throw new Error('Enter a valid MicroRunner service ID for channel '+(i+1)+'.');
    try { if(raw.length>512||!/^https:\/\//i.test(raw)||/[?#\s]/.test(raw)) throw Error(); url=new URL(raw); } catch { throw new Error('Enter a public HTTPS URL without credentials, query, or fragment for channel '+(i+1)+'.'); }
    if(url.protocol!=='https:'||url.username||url.password||url.port||!/^([a-z0-9-]+\.)+[a-z]{2,}$/i.test(url.hostname)||/\.(localhost|local|internal|lan|home|arpa|test|invalid|example|onion)$/i.test(url.hostname)) throw new Error('Enter a public HTTPS hostname for channel '+(i+1)+'.');
    const key=service+' '+url.href;
    if(seen.has(key))throw new Error('This service and URL are already listed.');
    seen.add(key);
    return {name,service,url:url.href};
  });
}
export function loadChannels(storage,id,fallback=[]) {
  try {const raw=storage.getItem(prefix+id); if(raw!==null)return validateChannels(JSON.parse(raw));}catch{/* retain rollback-safe fallback */}
  return fallback.map(row=>({...row}));
}
export function saveChannels(storage,id,rows) {
  const clean=validateChannels(rows);
  storage.setItem(prefix+id,JSON.stringify(clean));
  return clean;
}
export function removeChannels(storage,id){storage.removeItem(prefix+id);}

export function legacyChannels(profiles,primaryId,profileId) {
  if(primaryId!==profileId)return [];
  const labels=['MicroRunner Voice','MicroRunner Audio/Video','MicroRunner Group Meetings'];
  return CALL_ROUTES.filter((route,i)=>profiles.some(p=>Boolean(labels[i])&&p.provider==='cloudflare'&&p.description===labels[i]&&p.endpoint==='https://'+route.host))
    .map(({service,label,host,path})=>({service,name:label,url:'https://'+host+path}));
}
export function channelHealth(channel,{managed=false, running=false, reports={}, acknowledged=false, customerRoutes=[], privateMode=false}={}) {
  const matches=managed&&CALL_ROUTES.some(r=>r.service===channel.service&&knownUrl(r)===channel.url);
  const local=matches ? reports?.[channel.service] : null;
  if(!running) return {service:'Service: Stopped (tunnel down)',customer:'Customer routing: Inactive',report:'Health report: Tunnel down'};
  if(!matches)return {service:'Service: Not monitored',customer:'Customer routing: Not verified',report:'Health report: Not configured'};
  const service=local==='local_listener'?'Service: Running (local listener)':local==='local_origin_down'?'Service: Not listening':'Service: Checking';
  return {service,customer:acknowledged&&local==='local_listener'&&Array.isArray(customerRoutes)&&customerRoutes.includes(channel.service)?'Customer routing: Enabled':privateMode?'Customer routing: Disabled (private mode)':'Customer routing: Not verified',report:acknowledged&&['local_listener','local_origin_down'].includes(local)?'Health report: Acknowledged by Kamaji':'Health report: Pending'};
}
