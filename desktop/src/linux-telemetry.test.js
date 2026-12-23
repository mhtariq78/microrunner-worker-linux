import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createTelemetrySeries} from './linux-telemetry.js';
const snap=(t,cpu=[90,100],network=[['eth0',100,200]],boot=123,memory=[1024,4096])=>({host_telemetry:{schema:1,boot_epoch:boot,uptime_ms:t,cpu_ticks:cpu,memory_bytes:memory,network_bytes:network}});
test('first real memory sample, then real cpu and network deltas',()=>{
 let now=10;const s=createTelemetrySeries(()=>now);
 let a=s.accept(snap(1000));assert.equal(a.system_indicators.latest.cpu_percent,null);assert.equal(a.system_indicators.latest.memory_used_bytes,1024);
 now+=5000;a=s.accept(snap(6000,[140,200],[['eth0',600,1200]]));
 assert.equal(a.system_indicators.latest.cpu_percent,50);assert.equal(a.system_indicators.latest.receive_bps,800);assert.equal(a.system_indicators.latest.send_bps,1600);
 assert.equal(a.system_indicators.trend.length,2);assert.equal(a.system_indicators.trend[0][0],5);
 now+=16000;assert.equal(s.age(a).system_indicators.sample_age_seconds,16);
});
test('counter reset, adapter change, gaps and reboot are never zero usage',()=>{
 const s=createTelemetrySeries(()=>0);s.accept(snap(1000));
 let a=s.accept(snap(2000,[1,2],[['eth1',100,100]]));assert.equal(a.system_indicators.latest.cpu_percent,null);assert.equal(a.system_indicators.latest.receive_bps,null);
 a=s.accept(snap(25000));assert.equal(a.system_indicators.latest.cpu_percent,null);
 a=s.accept(snap(1000,[10,100],[['eth0',10,20]],124));assert.equal(a.system_indicators.trend.length,1);assert.equal(a.system_indicators.latest.receive_bps,null);
});
test('missing readings, impossible memory and duplicate network rows fail closed',()=>{
 const s=createTelemetrySeries(()=>0);
 assert.equal(s.accept({}).system_indicators,undefined);
 s.accept(snap(1000));let a=s.accept(snap(6000,[100,150],[['eth0',120,200],['eth0',130,300]],123,[500,1]));
 assert.equal(a.system_indicators.latest.receive_bps,null);assert.equal(a.system_indicators.latest.memory_used_bytes,null);
});
test('unchanged raw sample does not reset staleness',()=>{
 let now=0;const s=createTelemetrySeries(()=>now);s.accept(snap(1000));now=20000;
 assert.equal(s.accept(snap(1000)).system_indicators.sample_age_seconds,20);
});
