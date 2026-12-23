// Connection uses the persisted Settings profile; it never writes profile fields.
const fields=[['worker_name',96],['operator_name',96],['email',254],['phone',48],['city',80],['country',80],['site',96],['address',400]];
export function connectionProfile(settings) {
 const raw=settings?.doc?.profile;
 if(!raw || typeof raw!=='object') return null;
 return Object.fromEntries(fields.map(([key,max])=>[key,typeof raw[key]==='string'?raw[key].trim().slice(0,max):'']));
}
export function readyProfile(profile) {
 return !!(profile?.worker_name && profile?.operator_name && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(profile?.email??''));
}
export function canRetryEnrollment(action, state) {
 return ['status','approval'].includes(action)&&['busy','service_unavailable'].includes(state);
}
