// Numbers are only for the exact published release, on this Debian runtime.
const cap=Number.MAX_SAFE_INTEGER;
const miB=(x)=>Number.isSafeInteger(x)&&x>0&&x<=cap?x:null;
const hash=(s)=>typeof s==='string'&&/^[a-f0-9]{64}$/.test(s);
export function debianMemory(row){
  const req=row?.runtime_requirements;
  if(!req||req.runtime!=='linux-podman'||!hash(row.release_sha256)||req.release_sha256!==row.release_sha256)
    return {minimum:null,peak:null};
  return {minimum:miB(req.minimum_mib),peak:miB(req.measured_peak_mib)};
}
