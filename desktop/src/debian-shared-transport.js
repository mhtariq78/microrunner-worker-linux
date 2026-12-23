const SAFE_READS = Object.freeze({
  worker_command: Object.freeze({
    snapshot: '/api/v1/status',
    refresh: '/api/v1/status',
    refresh_job_history: '/api/v1/status'
  }),
  worker_runtime_settings: Object.freeze({snapshot:'/api/v1/runtime'}),
  worker_system_settings: Object.freeze({snapshot:null}),
});

export function makeDebianSharedTransport({native, invokeNative, location, fetcher}) {
  return async function request(name, {command}={}) {
    const action=command?.action;
    const group=Object.hasOwn(SAFE_READS,name) ? SAFE_READS[name] : null;
    if (!group || !Object.hasOwn(group,action) || Object.keys(command).length!==1) {
      throw new Error('This control is not wired to the Linux Worker yet.');
    }
    if (native) return invokeNative(name,{command:{action}});
    if (location?.protocol !== 'https:' || typeof fetcher !== 'function') {
      throw new Error('The Worker management fallback requires HTTPS.');
    }
    const get=async (path)=>{
    const response=await fetcher(path,{
      method:'GET', credentials:'same-origin', mode:'same-origin',
      cache:'no-store', redirect:'error', headers:{Accept:'application/json'},
    });
    if (!response.ok || !/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type')??'')) {
      throw new Error('Live Worker diagnostics are unavailable.');
    }
    const value=await response.json();
    if (!value || typeof value!=='object' || Array.isArray(value)) {
      throw new Error('The Worker did not return valid diagnostics.');
    }
    return value;
    };
    if(name==="worker_system_settings") {
      const [system,setup,runtime]=await Promise.all([get("/api/v1/system"),get("/api/v1/setup"),get("/api/v1/runtime")]);
      return {system,setup,runtime};
    }
    return get(group[action]);
  };
}

// Only explicit server-approved paired Admin devices can use this command
// path. The gateway derives the certificate identity, never the browser.
export async function pairedAdminCommand({location,fetcher},command){
  if(location?.protocol!=='https:'||typeof fetcher!=='function')throw new Error('Paired management requires HTTPS.');
  const allowed=['capabilities','status','agreements','lease','agreement-save-set','relink','check-relink','virtualization','admin-support'];
  if(!command||!allowed.includes(command.action)||(command.action==='admin-support'&&(command.mode!=='status'||Object.keys(command).length!==2)))throw new Error('This operation is not available remotely.');
  const raw=JSON.stringify(command);
  if(raw.length>2048)throw new Error('Admin command exceeds the limit.');
  const response=await fetcher('/api/v1/admin/command',{
    method:'POST',credentials:'same-origin',mode:'same-origin',cache:'no-store',redirect:'error',
    headers:{'Content-Type':'application/json','X-MR-Worker-Admin':'1',Accept:'application/json'},body:raw
  });
  if(!response.ok||!/^application\/json(?:\s*;|$)/i.test(response.headers.get('content-type')??''))throw new Error('Paired Admin access is unavailable.');
  const value=await response.json();
  if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('Invalid Admin response.');
  return value;
}
