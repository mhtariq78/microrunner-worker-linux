import assert from 'node:assert/strict';
import {test} from 'node:test';
import {makeDebianSharedTransport as make} from './debian-shared-transport.js';

test('native desktop invokes the same narrow Worker command', async()=>{
  const call=make({native:true,invokeNative:async(...args)=>args});
  assert.deepEqual(await call('worker_command',{command:{action:'snapshot'}}),['worker_command',{command:{action:'snapshot'}}]);
});
test('HTTPS reads same-origin live Worker data and forbids redirects/cache',async()=>{
  const body={control:{state:'checking',dispatch_enabled:false}};
  const call=make({location:{protocol:'https:'},fetcher:async(p,opts)=>{
    assert.equal(p,'/api/v1/status'); assert.equal(opts.redirect,'error');
    assert.equal(opts.mode,'same-origin'); assert.equal(opts.cache,'no-store');
    return {ok:true,headers:{get:()=> 'application/json; charset=utf-8'},json:async()=>body};
  }});
  assert.deepEqual(await call('worker_command',{command:{action:'refresh'}}),body);
});
test('does not send sensitive or unknown commands from either surface', async()=>{
  for(const native of [true,false]){
    const absent=()=>assert.fail('Not allowed to call transport');
    const call=make({native,location:{protocol:'https:'},invokeNative:absent,fetcher:absent});
    for(const input of [['worker_command',{action:'start_job'}],['worker_command',{action:'snapshot',token:'not-used'}],['worker_settings',{action:'snapshot'}],['toString',{action:'snapshot'}]]){
      await assert.rejects(call(input[0],{command:input[1]}),/not wired/);
    }
  }
});
test('fallback fails closed on HTTP, denied response, non-JSON and invalid root',async()=>{
  for(const [protocol,response,re] of [['http:',null,/requires HTTPS/],['https:',{ok:false},/unavailable/],['https:',{ok:true,headers:{get:()=> 'text/html'}},/unavailable/],['https:',{ok:true,headers:{get:()=> 'application/json'},json:async()=>[]},/not return valid/]]){
    const call=make({location:{protocol},fetcher:async()=>response??assert.fail('HTTP fetch should not run')});
    await assert.rejects(call('worker_runtime_settings',{command:{action:'snapshot'}}),re);
  }
});
test('browser system settings use only the three sanitized native snapshots',async()=>{
  const paths=[];
  const call=make({location:{protocol:'https:'},fetcher:async(path,opts)=>{
    paths.push(path);
    assert.equal(opts.method,'GET');
    assert.equal(opts.credentials,'same-origin');
    return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({path})};
  }});
  assert.deepEqual(await call('worker_system_settings',{command:{action:'snapshot'}}),{
    system:{path:'/api/v1/system'}, setup:{path:'/api/v1/setup'}, runtime:{path:'/api/v1/runtime'}
  });
  assert.deepEqual(paths,['/api/v1/system','/api/v1/setup','/api/v1/runtime']);
  await assert.rejects(call('worker_system_settings',{command:{action:'save'}}),/not wired/);
});