import test from 'node:test';
import assert from 'node:assert/strict';
import {createHttpsEnrollment,publicCsr} from './https-admin-enrollment.js';
const csr='-----BEGIN CERTIFICATE REQUEST-----\nQUJDRA==\n-----END CERTIFICATE REQUEST-----\n';
const cert=csr.replaceAll('CERTIFICATE REQUEST','CERTIFICATE');
const fp='ab'.repeat(32), nonce='12'.repeat(32);
test('public PEM only, one request, size bounded',()=>{
 assert.equal(publicCsr(csr.replaceAll('\n','\r\n')),csr);
 for(const value of [csr.repeat(2),cert,csr+'-----BEGIN PRIVATE KEY-----\nQUJDRA==\n-----END PRIVATE KEY-----', 'x'.repeat(16385),null]) assert.throws(()=>publicCsr(value));
});
test('browser cannot dispatch enrollment IPC, including status',async()=>{
 let invokes=0; const c=createHttpsEnrollment(false,async()=>++invokes);
 await assert.rejects(c.status(),/Native Worker/);
 await assert.rejects(c.review(csr,'worker'),/Native Worker/);
 await assert.rejects(c.approve({}),/Native Worker/);
 await assert.rejects(c.revoke('worker',fp),/Native Worker/);
 assert.equal(invokes,0);
});
test('unavailable broker status is fail-closed and injects no devices',async()=>{
 const c=createHttpsEnrollment(true,async()=>({schema:1,state:'unavailable',can_manage:true,devices:[{fingerprint:fp}]}));
 assert.deepEqual(await c.status(),{state:'unavailable',devices:[]});
});
test('native fixture reviews one CSR and keeps approval bound to worker and fingerprint',async()=>{
 const response={schema:1, worker_id:'worker',csr_fingerprint:fp,review_nonce:nonce};
 const c=createHttpsEnrollment(true,async(command,payload)=>{
   if(command==='https_admin_review_csr'){
     assert.deepEqual(payload,{command:{worker_id:'worker',public_csr_pem:csr}});return response;
   }
   assert.equal(command,'https_admin_approve_csr');
   assert.deepEqual(payload,{command:{worker_id:'worker',csr_fingerprint:fp,review_nonce:nonce}});
   return {...response,public_certificate_pem:cert,certificate_fingerprint:fp};
 });
 const reviewed=await c.review(csr,'worker');
 assert.equal((await c.approve(reviewed)).public_certificate_pem,cert);
});
test('unsafe or stale issuance output is not shown',async()=>{
 const decision={worker_id:'worker',csr_fingerprint:fp,review_nonce:nonce};
 for(const response of [
   {worker_id:'other',public_certificate_pem:cert},
   {worker_id:'worker',public_certificate_pem:cert+'-----BEGIN PRIVATE KEY-----'},
 ]) {
   const c=createHttpsEnrollment(true,async()=>({schema:1,csr_fingerprint:fp,certificate_fingerprint:fp,...response}));
   await assert.rejects(c.approve(decision));
 }
});
