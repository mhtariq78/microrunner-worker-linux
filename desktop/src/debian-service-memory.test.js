import assert from 'node:assert/strict';
import {test} from 'node:test';
import {debianMemory} from './debian-service-memory.js';
test('uses only exact Debian runtime release numbers',()=>{
 const release_sha256='1'.repeat(64);
 const req={runtime:'linux-podman',release_sha256,minimum_mib:1024,measured_peak_mib:95};
 assert.deepEqual(debianMemory({release_sha256,runtime_requirements:req}),{minimum:1024,peak:95});
 assert.deepEqual(debianMemory({release_sha256,runtime_requirements:{...req,release_sha256:'2'.repeat(64)}}),{minimum:null,peak:null});
 assert.deepEqual(debianMemory({release_sha256,runtime_requirements:{...req,runtime:'standalone'}}),{minimum:null,peak:null});
 assert.deepEqual(debianMemory({release_sha256,runtime_requirements:{...req,minimum_mib:'512'}}),{minimum:null,peak:95});
 assert.deepEqual(debianMemory({}),{minimum:null,peak:null});
});
