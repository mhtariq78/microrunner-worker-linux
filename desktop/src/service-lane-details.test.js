import {test} from 'node:test';
import assert from 'node:assert/strict';
import {serviceLaneDetails} from './service-lane-details.js';
const lines=(row,runtime)=>serviceLaneDetails(row,runtime).map(lane=>lane.details.join(' '));
const detected={choices:{standalone:false,windows_containers:true,podman:false},inventory:{windows_host_compute:'present',wsl_launcher:'present'},capability:{standalone:'ready',windows_process:'unknown',windows_hyperv:'ready',podman:'unknown'}};
test('all lanes explain a missing mapping independently of existing machine evidence',()=>{
 const scenarios=[{}, {runtime_lanes:{standalone:'true',podman:1,windows_process:null}}];
 for(const row of scenarios){
  const reports=lines(row,detected);
  assert.equal(reports.length,3);
  assert.ok(reports.every(lane=>lane.startsWith('No verified service variant')));
 }
});
test('Windows process and Hyper-V proof cannot substitute for each other',()=>{
 const [,windows]=lines({runtime_lanes:{windows_process:true}},detected);
 assert.match(windows,/process isolation\./);
 assert.match(windows,/Windows process isolation has no fresh/);
 assert.doesNotMatch(windows,/Hyper-V isolation readiness is verified/);
 assert.match(windows,/Runtime preference: selected/);
});
test('WSL launcher and Windows prerequisites remain detection, not verified readiness',()=>{
 const [,windows,podman]=lines({runtime_lanes:{podman:true,windows_process:true}},
   {...detected,windows_process:{host_compute:'access_denied',portable_bundle:'matching'}});
 assert.match(windows,/could not query/);
 assert.match(windows,/does not prove a container run/);
 assert.match(podman,/does not verify a Linux kernel or Podman/);
 assert.match(podman,/Podman has no fresh/);
});
test('local choice is distinct from fixture proof and absent evidence does not claim readiness',()=>{
 const [known]=lines({runtime_lanes:{standalone:true}},detected);
 assert.match(known,/readiness is verified/);
 assert.match(known,/preference: not selected/);
 assert.ok(lines({runtime_lanes:{standalone:true}},null).every(l=>!/readiness is verified/.test(l)));
});
