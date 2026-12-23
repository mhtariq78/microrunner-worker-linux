import test from 'node:test';
import assert from 'node:assert/strict';
import {connectionProfile,readyProfile,canRetryEnrollment} from './connection-profile.js';
test('only saved profile fields, no credential or channel metadata',()=>{
 const held={doc:{profile:{worker_name:' Worker ',operator_name:' Operator ',email:' owner@example.test ',phone:' 123 ',credential:'no'},tunnels:[{token:'no'}]}};
 const before=JSON.stringify(held);const p=connectionProfile(held);
 assert.equal(p.worker_name,'Worker');assert.equal(p.email,'owner@example.test');assert.equal(p.phone,'123');assert.equal(p.credential,undefined);assert.equal(p.tunnels,undefined);
 assert.equal(JSON.stringify(held),before);assert.equal(readyProfile(p),true);
});
test('incomplete or malformed Settings does not start enrollment',()=>{
 for(const raw of [null,{}, {doc:{profile:{worker_name:'x',operator_name:'y',email:'bad'}}}, {doc:{profile:{email:'owner@example.test'}}}])
  assert.equal(readyProfile(connectionProfile(raw)),false);
});
test('only transient approval/status errors are retried',()=>{
 for(const s of ['busy','service_unavailable'])assert.equal(canRetryEnrollment('approval',s),true);
 for(const s of ['rejected','expired','local_admin_required','invalid_code'])assert.equal(canRetryEnrollment('approval',s),false);
 assert.equal(canRetryEnrollment('request','busy'),false);assert.equal(canRetryEnrollment('verify','busy'),false);
});
