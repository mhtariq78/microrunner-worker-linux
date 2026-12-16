// Explanations only. Agreement selection and remote eligibility are native.
const defs=[
 ['standalone','Standalone','standalone'],
 ['windows','Windows Containers','windows_containers'],
 ['podman','Podman','podman'],
];
const title={present:'detected',not_found:'not detected',unknown:'not verified'};
const observed=(inventory,key)=>title[inventory?.[key]]??title.unknown;
function proof(runtime,key,label){
 if(!runtime)return label+' proof has not been checked in this view.';
 return runtime.capability?.[key]==='ready'?label+' readiness is verified for this device.':
  runtime.capability?.[key]==='degraded'?label+' check failed or degraded. A fresh successful proof is needed.':
  label+' has no fresh verified runtime proof.';
}
function standaloneProof(runtime){
 const fixture=runtime?.standalone_fixture;
 switch(fixture?.state){
  case 'unavailable': return 'Link this Worker to check the bundled private PNG fixture.';
  case 'untested': return 'The bundled private PNG fixture has not run for this enrollment.';
  case 'pending': return 'The bundled private PNG fixture is being checked.';
  case 'expired': return 'The previous private PNG proof expired; a fresh check is needed.';
  case 'failed': return 'The bundled private PNG check failed. A fresh successful check is needed.';
  case 'passed': return 'The bundled private PNG fixture passed locally; customer dispatch is not verified.';
  default: return proof(runtime,'standalone','The bundled private fixture');
 }
}
const compute={
 running:'Windows Host Compute service was running when checked.',
 not_running:'Windows Host Compute service was not running when checked.',
 missing:'Windows Host Compute service was not found.',
 access_denied:'The Worker account could not query the Host Compute service.',
 unknown:'Windows Host Compute service status was not verified.',
};
const portable={
 matching:'The portable files matched the reviewed hashes; that does not prove a container run.',
 missing:'The reviewed portable runtime bundle was not found beside this Worker.',
 mismatch:'The portable runtime bundle did not match the reviewed files.',
 check_incomplete:'The portable runtime bundle could not be verified.',
};
export function serviceLaneDetails(row,runtime){
 const map=row?.runtime_lanes;
 const support=key=>map?.[key]===true;
 return defs.map(([key,label,pref])=>{
  const mapping=key==='windows'?[support('windows_process')&&'process isolation',support('windows_hyperv')&&'Hyper-V isolation'].filter(Boolean):[];
  const mapped=key==='windows'?mapping.length>0:support(key);
  const details=[mapped?(key==='windows'?'Mapped service variant: '+mapping.join(', ')+'.':'An exact service variant is mapped to this lane.'):
   'No verified service variant is mapped to this lane. A matching service-specific definition is needed.'];
  if(key==='standalone'){
   details.push(standaloneProof(runtime));
  }else if(key==='windows'){
   details.push('Windows Host Compute files '+observed(runtime?.inventory,'windows_host_compute')+' (inventory only).');
   if(runtime?.windows_process){
    if(compute[runtime.windows_process.host_compute])details.push(compute[runtime.windows_process.host_compute]);
    if(portable[runtime.windows_process.portable_bundle])details.push(portable[runtime.windows_process.portable_bundle]);
   }
   if(!mapped||support('windows_process')) details.push(proof(runtime,'windows_process','Windows process isolation'));
   if(!mapped||support('windows_hyperv')) details.push(proof(runtime,'windows_hyperv','Windows Hyper-V isolation'));
  }else{
   details.push('WSL launcher '+observed(runtime?.inventory,'wsl_launcher')+' (does not verify a Linux kernel or Podman).');
   details.push(proof(runtime,'podman','Podman'));
  }
  if(typeof runtime?.choices?.[pref]==='boolean'){
   details.push(runtime.choices[pref]?'Runtime preference: selected.':'Runtime preference: not selected. Choose it in Runtime only after it is verified.');
  }else details.push('Runtime preference has not been checked in this view.');
  return {key,label,details};
 });
}
