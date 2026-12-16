import test from 'node:test';
import assert from 'node:assert/strict';
import {CALL_ROUTES, routeForService, routeStatus, groupCloudflareProfiles} from './call-routes.js';

test('exact service IDs get separate origins; other jobs and proof do not map', () => {
  assert.equal(CALL_ROUTES.length, 7);
  assert.deepEqual(CALL_ROUTES.map(({service, host, path, port}) => [service, host, path, port]), [
    ['voice-call','voice.microrunner.top','/voice/',18744],
    ['video-call','av.microrunner.top','/video/',18745],
    ['group-meetup','stream.microrunner.top','/group-meetup/',18746],
    ['group-voice-call','stream.microrunner.top','/group-voice/',18747],
    ['group-video-call','stream.microrunner.top','/group-video/',18748],
    ['screen-share','stream.microrunner.top','/screen-share/',18749],
    ['one-to-one-meetup','stream.microrunner.top','/meetup/',18750],
  ]);
  assert.equal(routeForService('unknown-service'), null);
  assert.equal(routeForService('group-meetup/../../manage'), null);
  assert.equal(routeForService('proof'), null);
});
test('a running connector does not make a service eligible', () => {
  for (const route of CALL_ROUTES) {
    assert.equal(routeStatus(route, {running:false}), 'Paused: tunnel down');
    assert.equal(routeStatus(route, {running:true}, {[route.service]:'local_origin_down'}), 'Paused: service not listening');
    assert.equal(routeStatus(route, {running:true}, {[route.service]:'local_listener'}), 'Local port open; waiting for Kamaji verification');
    assert.equal(routeStatus(route, {running:true}), 'Service route not verified');
  }
});

test('legacy route copies collapse under the only matching tunnel without mutating storage', () => {
  const parent={id:'base',provider:'cloudflare',description:'Cloudflare worker proof',endpoint:'https://stream.microrunner.top'};
  const old=[
   {id:'v',provider:'cloudflare',description:'MicroRunner Voice',endpoint:'https://voice.microrunner.top'},
   {id:'av',provider:'cloudflare',description:'MicroRunner Audio/Video',endpoint:'https://av.microrunner.top'},
   {id:'g',provider:'cloudflare',description:'MicroRunner Group Meetings',endpoint:'https://stream.microrunner.top'}
  ];
  const custom={id:'custom',provider:'cloudflare',description:'Other tenant route',endpoint:'https://other.invalid'};
  const rows=[...old,parent,custom];
  assert.deepEqual(groupCloudflareProfiles(rows,'base'), {primary:parent,profiles:[parent,custom]});
  assert.deepEqual(groupCloudflareProfiles([parent],undefined), {primary:parent,profiles:[parent]});
  assert.equal(rows.length,5);
  const other={...parent,id:'alternative',description:'Different connection'};
  assert.deepEqual(groupCloudflareProfiles([...rows,other],undefined), {primary:null,profiles:[...rows,other]});
  assert.equal(groupCloudflareProfiles([...rows,other],'alternative').primary.id,'alternative');
  assert.ok(groupCloudflareProfiles(rows,'g').profiles.some(p=>p.id==='g'));
});
