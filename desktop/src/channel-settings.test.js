import test from 'node:test';
import assert from 'node:assert/strict';
import {channelHealth,validateChannels,loadChannels,saveChannels,removeChannels,legacyChannels} from './channel-settings.js';
const voice={name:'Voice',service:'voice-call',url:'https://voice.microrunner.top/voice/'};
test('each provider profile has its own persistent channel subset',()=>{
 const store=new Map(), storage={getItem:k=>store.get(k)??null,setItem:(k,v)=>store.set(k,v),removeItem:k=>store.delete(k)};
 saveChannels(storage,'cloudflare:a',[voice]);saveChannels(storage,'cloudflare:b',[]);
 saveChannels(storage,'tailscale_funnel:a',[{...voice,url:'https://calls.tail123.ts.net/'}]);
 assert.deepEqual(loadChannels(storage,'cloudflare:a'),[voice]);
 assert.deepEqual(loadChannels(storage,'cloudflare:b',[voice]),[]);
 assert.equal(loadChannels(storage,'tailscale_funnel:a')[0].url,'https://calls.tail123.ts.net/');
 removeChannels(storage,'cloudflare:a');assert.deepEqual(loadChannels(storage,'cloudflare:a'),[]);
});
test('invalid route forms never persist',()=>{
 for(const url of ['http://host.site','https://user@host.site','https://host.site/x?token=secret','https://127.0.0.1','https://host.site:8443','https://host.site/#token','https://host.local'])assert.throws(()=>validateChannels([{...voice,url}]));
 assert.throws(()=>validateChannels([voice,voice]));
 assert.equal(validateChannels([{...voice,url:'https://calls.site/group/'}])[0].url,'https://calls.site/group/');
});
test('only exact monitored service and URL pairs inherit health',()=>{
 const facts={managed:true,running:true,acknowledged:true,privateMode:true,reports:{'voice-call':'local_listener'}};
 assert.match(channelHealth(voice,facts).service,/Running/);
 assert.match(channelHealth(voice,facts).customer,/Disabled/);
 assert.match(channelHealth(voice,facts).report,/Acknowledged/);
 assert.match(channelHealth({...voice,url:'https://other.site/'},facts).service,/Not monitored/);
 assert.match(channelHealth(voice,{...facts,managed:false}).service,/Not monitored/);
 assert.match(channelHealth(voice,{...facts,running:false}).service,/Stopped/);
});
test('migration only derives actual legacy rows for their own connection',()=>{
 const p={provider:'cloudflare',description:'MicroRunner Voice',endpoint:'https://voice.microrunner.top'};
 assert.deepEqual(legacyChannels([p],'owner','owner'),[{...voice,name:'Voice call'}]);
 assert.deepEqual(legacyChannels([p],'owner','different'),[]);
 assert.deepEqual(legacyChannels([],'owner','owner'),[]);
});


test('customer routing is enabled only for exact healthy routes confirmed by the gateway', () => {
 const m={name:'One-to-One Meetup',service:'one-to-one-meetup',url:'https://stream.microrunner.top/meetup/'};
 const v={name:'Voice call',service:'voice-call',url:'https://voice.microrunner.top/voice/'};
 const facts={managed:true,running:true,acknowledged:true,privateMode:true,reports:{[m.service]:'local_listener',[v.service]:'local_listener'},customerRoutes:[m.service]};
 assert.equal(channelHealth(m,facts).customer,'Customer routing: Enabled');
 assert.match(channelHealth(v,facts).customer,/Disabled/);
 assert.match(channelHealth(m,{...facts,acknowledged:false}).customer,/Disabled/);
 assert.match(channelHealth(m,{...facts,reports:{[m.service]:'local_origin_down'}}).customer,/Disabled/);
 assert.match(channelHealth(m,{...facts,running:false}).customer,/Inactive/);
});
