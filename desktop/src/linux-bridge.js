import { invoke as nativeInvoke, isTauri } from '@tauri-apps/api/core';
import { makeDebianSharedTransport,pairedAdminCommand } from './debian-shared-transport.js';

import {createHttpsEnrollment} from './https-admin-enrollment.js';

const native=isTauri();
export const httpsAdminEnrollment=createHttpsEnrollment(native,nativeInvoke);
export const nativeDesktop=native;
export function localKamajiEnrollment(command) {
  if (native) return nativeInvoke('kamaji_enrollment',{command});
  if(browserPreview)throw new Error('Paired management is unavailable in preview.');
  return pairedAdminCommand({location:globalThis.location,fetcher:globalThis.fetch?.bind(globalThis)},command);
}
export function adminSupportCommand(command) {
 if(!command||command.action!=='admin-support')throw new Error('Invalid support operation.');
 if(native)return nativeInvoke('worker_admin_support',{command});
 if(browserPreview||command.mode!=='status')throw new Error('Physical console required.');
 return localKamajiEnrollment(command);
}
export function closeNativeWindow() {
  if(!native) throw new Error("Close the browser tab to leave the Worker console.");
  return nativeInvoke("worker_close_window");
}
const shared=import.meta.env.VITE_WORKER_UI_TRANSPORT==='shared';
export const browserPreview = !native && !shared;


// Dedicated draft-only transport, separate from enrollment/lease commands.
export async function tunnelDraftCommand(command) {
  if(!command||command.action!=='tunnel-drafts'||!['status','save','channels','remove'].includes(command.mode))throw new Error('Invalid tunnel draft request.');
  const body=JSON.stringify(command);
  if(new TextEncoder().encode(body).length>32000)throw new Error('Tunnel draft request exceeds the limit.');
  if(native)return nativeInvoke('worker_tunnel_drafts',{command});
  if(browserPreview||globalThis.location?.protocol!=='https:')throw new Error('Protected tunnel draft access unavailable.');
  const response=await fetch('/api/v1/admin/tunnel-drafts',{method:'POST',credentials:'same-origin',mode:'same-origin',cache:'no-store',redirect:'error',
    headers:{'Content-Type':'application/json','X-MR-Worker-Admin':'1',Accept:'application/json'},body});
  if(!response.ok||!/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type')??''))throw new Error('Protected tunnel draft access unavailable.');
  return response.json();
}

const readCommands = {
  worker_command: new Set(['snapshot','refresh','refresh_job_history']),
  worker_runtime_settings: new Set(['snapshot']),
  worker_settings: new Set(['snapshot']),
  worker_system_settings: new Set(['snapshot']),
};
const live=makeDebianSharedTransport({
  native, invokeNative:nativeInvoke, location:globalThis.location,
  fetcher:globalThis.fetch?.bind(globalThis),
});
export async function invoke(name, {command} = {}) {
  const action=command?.action;
  if(name==='worker_virtualization'){
    if(native)return nativeInvoke(name,{command});
    if(!shared)throw new Error('Dedicated VM setup control is unavailable.');
    return localKamajiEnrollment(command);
  }
  if (native && name==='worker_command' && action==='request_pairing_email') {
    const {email,profile,requested_lease}=command;
    return localKamajiEnrollment({action:'request',email,profile,...(requested_lease?{requested_lease}:{})});
  }
  if (native && name==='worker_command' && action==='verify_pairing_code') {
    return localKamajiEnrollment({action:'verify',code:command.code});
  }
  if (name === 'worker_enrollment_lease' && (native||shared)) {
    const got=await localKamajiEnrollment({action:'lease',lease:command});
    if(got?.state==='lease_view' && got.lease) return got.lease;
    throw new Error({
      lease_unavailable:'Kamaji has not enabled lease management for this Worker.',
      lease_conflict:'The lease changed or expired. Check its current state first.',
      not_linked:'Connect this Worker before checking its lease.',
      invalid_lease:'Choose a valid lease duration and expiry action.',
      busy:'The Worker is processing another request. Try again.'
    }[got?.state]??'Kamaji could not check this lease.');
  }
  if (native && name==="worker_settings" && ["snapshot","update","save"].includes(action)) {
    return nativeInvoke(name,{command});
  }
  if (!Object.hasOwn(readCommands, name) || !readCommands[name].has(action)) {
    throw new Error('This action is not available until the Linux Worker is connected.');
  }
  // Settings data is not yet a live Debian endpoint. Only the explicit
  // presentation preview may supply an empty placeholder.
  if(name === "worker_system_settings" && !native && !shared) throw new Error("Live Debian host settings are unavailable in preview.");
  if(shared) return live(name,{command});
  if (name === 'worker_settings') return {service_paths:{}};
  if (native) return nativeInvoke(name, {command:{action}});
  const local=import.meta.glob('./linux-preview-snapshot.json');
  const {default:snapshots}=local['./linux-preview-snapshot.json']
    ? await local['./linux-preview-snapshot.json']()
    : await import('./linux-preview-default.json');
  return structuredClone(name === 'worker_command' ? snapshots.worker : snapshots.runtime);
}
