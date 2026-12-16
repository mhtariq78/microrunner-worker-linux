import { invoke as nativeInvoke, isTauri } from '@tauri-apps/api/core';
import snapshots from './linux-preview-snapshot.json';

export const browserPreview = !isTauri();
const readCommands = {
  worker_command: new Set(['snapshot','refresh','refresh_job_history']),
  worker_runtime_settings: new Set(['snapshot']),
  worker_settings: new Set(['snapshot']),
};

export function invoke(name, {command} = {}) {
  const action = command?.action;
  if (!Object.hasOwn(readCommands, name) || !readCommands[name].has(action)) {
    return Promise.reject(new Error('This action is not available until the Linux Worker is connected.'));
  }
  if (name === 'worker_settings') return Promise.resolve({service_paths:{}});
  if (!browserPreview) return nativeInvoke(name, {command:{action}});
  return Promise.resolve(structuredClone(name === 'worker_command' ? snapshots.worker : snapshots.runtime));
}
