// MicroRunner's managed Cloudflare call routes. Configured never means verified.
export const CALL_ROUTES = Object.freeze([
  Object.freeze({service:'voice-call', label:'Voice call', host:'voice.microrunner.top', path:'/voice/', port:18744}),
  Object.freeze({service:'video-call', label:'Audio/video call', host:'av.microrunner.top', path:'/video/', port:18745}),
  Object.freeze({service:'group-meetup', label:'Group meetings', host:'stream.microrunner.top', path:'/group-meetup/', port:18746}),
  Object.freeze({service:'group-voice-call', label:'Group Voice Call', host:'stream.microrunner.top', path:'/group-voice/', port:18747}),
  Object.freeze({service:'group-video-call', label:'Group Video Call', host:'stream.microrunner.top', path:'/group-video/', port:18748}),
  Object.freeze({service:'screen-share', label:'Screen Share', host:'stream.microrunner.top', path:'/screen-share/', port:18749}),
  Object.freeze({service:'one-to-one-meetup', label:'One-to-One Meetup', host:'stream.microrunner.top', path:'/meetup/', port:18750}),
]);

export function routeForService(id) {
  return CALL_ROUTES.find(route => route.service === id) ?? null;
}

export function routeStatus(route, connector, reports={}) {
  if (!routeForService(route?.service)) return 'Unknown service';
  if (!connector?.running || reports[route.service]==='tunnel_offline') return 'Paused: tunnel down';
  if (reports[route.service]==='local_origin_down') return 'Paused: service not listening';
  if (reports[route.service]==='local_listener') return 'Local port open; waiting for Kamaji verification';
  return 'Service route not verified';
}

export const MANAGED_TUNNEL_ENDPOINT = 'https://stream.microrunner.top';
const LEGACY_LABELS = ['MicroRunner Voice','MicroRunner Audio/Video','MicroRunner Group Meetings'];

export function groupCloudflareProfiles(rows, activeId) {
  const legacy = row => row.provider === 'cloudflare' && CALL_ROUTES.some((route, i) =>
    Boolean(LEGACY_LABELS[i]) && row.description === LEGACY_LABELS[i] && row.endpoint === 'https://' + route.host);
  const parents = rows.filter(row => row.provider === 'cloudflare' &&
    row.endpoint === MANAGED_TUNNEL_ENDPOINT && !legacy(row));
  const primary = parents.find(row => row.id === activeId) ??
    (parents.length === 1 ? parents[0] : null);
  // Rollback-safe: no deletion, token read, or inferred link when ambiguous.
  const profiles = primary ? rows.filter(row => row.id === activeId || !legacy(row)) : rows;
  return {primary, profiles};
}
