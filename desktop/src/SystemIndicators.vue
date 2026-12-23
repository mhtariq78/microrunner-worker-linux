<script setup>
import { computed } from 'vue';
const props = defineProps({ snapshot: Object });
const goodNumber = (v) => typeof v === 'number' && Number.isFinite(v) && v >= 0;
const sample = computed(() => props.snapshot?.system_indicators);
const age = computed(() => sample.value?.sample_age_seconds);
const fresh = computed(() => goodNumber(age.value) && age.value <= 15);
const current = computed(() => fresh.value ? sample.value?.latest : null);
const percent = (n) => goodNumber(n) ? Math.min(100, n) : null;
const ramPercent = (sample) => goodNumber(sample?.memory_used_bytes) && sample.memory_total_bytes > 0 ?
  percent(sample.memory_used_bytes / sample.memory_total_bytes * 100) : null;
const cpu = computed(() => percent(current.value?.cpu_percent));
const ram = computed(() => ramPercent(current.value));
const gib = (b) => (b / 1073741824).toFixed(1);
const rate = (n) => !goodNumber(n) ? 'Not measured' : n >= 1000000 ?
  (n / 1000000).toFixed(2) + ' Mbps' : n >= 1000 ?
  (n / 1000).toFixed(1) + ' kbps' : Math.round(n) + ' bps';
const trend = computed(() => Array.isArray(sample.value?.trend) ? sample.value.trend : []);
const timeScale = computed(() => Math.min(900, Math.max(60, trend.value[0]?.[0] ?? 0)));
const bandwidthScale = computed(() => {
  let peak = 1000;
  for (const [, point] of trend.value) {
    if (goodNumber(point.receive_bps)) peak = Math.max(peak, point.receive_bps);
    if (goodNumber(point.send_bps)) peak = Math.max(peak, point.send_bps);
  }
  return peak;
});
function spark(pick, max) {
  const lines = [];
  let line = [], previous = null;
  for (const [pointAge, point] of trend.value) {
    const v = pick(point);
    if (!goodNumber(pointAge) || !goodNumber(v) || (previous !== null && previous - pointAge > 12)) {
      if (line.length > 1) lines.push(line.join(' '));
      line = [];
    }
    previous = goodNumber(pointAge) && goodNumber(v) ? pointAge : null;
    if (previous === null) continue;
    const x = 120 * (1 - Math.min(1, pointAge / timeScale.value));
    const y = 21 - 18 * Math.max(0, Math.min(1, v / max));
    line.push(x.toFixed(2) + ',' + y.toFixed(2));
  }
  if (line.length > 1) lines.push(line.join(' '));
  return lines;
}
const cpuLines = computed(() => spark((p) => p.cpu_percent, 100));
const ramLines = computed(() => spark(ramPercent, 100));
const receiveLines = computed(() => spark((p) => p.receive_bps, bandwidthScale.value));
const sendLines = computed(() => spark((p) => p.send_bps, bandwidthScale.value));
const internet = computed(() => {
  const state = current.value?.internet;
  if (state === 'connected') return { title:'Connected', tone:'good', detail:'Verified Worker connection to Kamaji' };
  if (state === 'limited') return { title:'Limited', tone:'warn', detail:'Worker did not confirm internet access' };
  if (state === 'disconnected') return { title:'Disconnected', tone:'warn', detail:'No connection reported by Worker' };
  return { title:'Not measured', tone:'', detail:'No fresh Worker connectivity sample' };
});
const kamaji = computed(() => {
  const h = props.snapshot?.health;
  const seconds = h?.heartbeat_age_seconds;
  const rtt = goodNumber(h?.heartbeat_round_trip_ms) ? ' · ' + Math.round(h.heartbeat_round_trip_ms) + ' ms round trip' : '';
  if(props.snapshot?.kamaji_checkin?.state==='checking') return {title:'Checked in',tone:'good',detail:'Kamaji acknowledged the latest Worker connection'};
  if(props.snapshot?.kamaji_checkin?.state==='stale') return {title:'Check-in stale',tone:'warn',detail:'No fresh Kamaji acknowledgement'};
  if(props.snapshot?.kamaji_checkin?.state==='unconfirmed') return {title:'Unconfirmed',tone:'warn',detail:'Kamaji did not acknowledge the latest check-in'};
  if (!props.snapshot?.pairing?.linked) {
    return { title:'Not linked', tone:'warn', detail:'Use Pairing to connect to Kamaji' };
  }
  if (!goodNumber(seconds)) return { title:'Awaiting check-in', tone:'', detail:'No heartbeat measured this session' };
  const stale = seconds > 75;
  return {
    title:stale ? 'Check-in stale' : 'Checked in',
    tone:stale ? 'warn' : 'good',
    detail:'Last heartbeat ' + Math.floor(seconds) + ' s ago' + rtt
  };
});
const tunnels = computed(() => {
  const n = props.snapshot?.network, result = [];
  const profiles = Array.isArray(n?.profiles) ? n.profiles : [];
  if (n?.cloudflare?.running || profiles.some(p=>p.provider==='cloudflare')) {
    result.push(['Cloudflare', n?.cloudflare?.running ?
      { title:'Connector running', tone:'', detail:'Public reachability is separate' } :
      { title:'Not running', tone:'warn', detail:'Check the saved connector in Network' }]);
  }
  if (n?.tailscale?.running || n?.tailscale?.error_phase || n?.tailscale?.proof_open ||
      profiles.some(p=>p.provider==='tailscale_funnel')) {
    result.push(['Tailscale', n?.tailscale?.error_phase ?
      { title:'Funnel error', tone:'warn', detail:'See Network for recovery options' } :
      n?.tailscale?.proof_open ? { title:'Proof listening', tone:'', detail:'Local listener only' } :
      n?.tailscale?.running ? { title:'Connector running', tone:'', detail:'Public reachability is separate' } :
      { title:'Not running', tone:'', detail:'No active connector reported' }]);
  }
  return result.length ? result : [['Worker tunnel',{title:'Not verified',tone:'',detail:'No active tunnel reported'}]];
});
const connections = computed(() => [['Internet', internet.value], ['Kamaji', kamaji.value], ...tunnels.value]);
</script>

<template>
  <div class="system-indicators" aria-label="System indicator measurements">
    <div class="meters">
      <div>
        <div class="readout"><strong>CPU</strong><span>{{cpu === null ? 'Not measured' : Math.round(cpu) + '%'}}</span></div>
        <meter v-if="cpu !== null" :value="cpu" max="100" aria-label="CPU usage percent"></meter>
        <svg v-if="cpuLines.length" viewBox="0 0 120 24" preserveAspectRatio="none" role="img" aria-label="CPU trend">
          <polyline v-for="line in cpuLines" :key="line" :points="line" class="receive" />
        </svg>
      </div>
      <div>
        <div class="readout"><strong>Memory</strong><span>{{ram === null ? 'Not measured' : gib(current.memory_used_bytes) + ' / ' + gib(current.memory_total_bytes) + ' GiB'}}</span></div>
        <meter v-if="ram !== null" :value="ram" max="100" aria-label="Memory usage percent"></meter>
        <svg v-if="ramLines.length" viewBox="0 0 120 24" preserveAspectRatio="none" role="img" aria-label="Memory usage trend">
          <polyline v-for="line in ramLines" :key="line" :points="line" class="receive" />
        </svg>
      </div>
    </div>
    <div class="traffic">
      <div class="readout"><strong>Network traffic</strong>
        <span class="legend"><span class="download">↓ {{rate(current?.receive_bps)}}</span><span class="upload">↑ {{rate(current?.send_bps)}}</span></span>
      </div>
      <svg v-if="receiveLines.length || sendLines.length" viewBox="0 0 120 24" preserveAspectRatio="none" role="img" aria-label="Download and upload rates; shared scale">
        <polyline v-for="line in receiveLines" :key="'down'+line" :points="line" class="receive" />
        <polyline v-for="line in sendLines" :key="'up'+line" :points="line" class="send" />
      </svg>
      <small>Active physical adapters. Actual traffic, not a speed test.</small>
    </div>
    <dl class="connections">
      <div v-for="[label,state] in connections" :key="label">
        <dt>{{label}}</dt><dd><span class="pill" :class="state.tone">{{state.title}}</span><small>{{state.detail}}</small></dd>
      </div>
    </dl>
    <small class="measured" role="status">
      {{fresh ? 'Device sampled ' + Math.floor(age) + ' s ago' :
        goodNumber(age) ? 'Device readings stale (' + Math.floor(age) + ' s ago)' : 'Waiting for device measurements'}}
    </small>
  </div>
</template>

<style scoped>
.system-indicators{min-width:0;flex:1;color:var(--ink);display:grid;grid-template-rows:minmax(75px,1fr) minmax(76px,1fr) minmax(min-content,1fr) auto;gap:8px}
.meters>div,.traffic{display:flex;flex-direction:column;min-width:0;border:1px solid var(--line);border-radius:6px;padding:8px;gap:4px}
.meters svg,.traffic svg{height:0;min-height:20px;flex:1}
.meters meter{flex:none}
.meters{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:0}
.readout{display:flex;justify-content:space-between;align-items:baseline;gap:6px;flex-wrap:wrap;font-size:12px}
.readout strong{font-size:13px}
meter{display:block;width:100%;height:10px;margin-top:4px;accent-color:#24568a}
.traffic small{margin-top:auto}
.legend{display:inline-flex;gap:9px;flex-wrap:wrap;font-variant-numeric:tabular-nums}
.download{color:#24568a}
.upload{color:#884313}
svg{display:block;width:100%;height:25px;margin:3px 0;color:#24568a}
polyline{fill:none;stroke-width:1.6px;vector-effect:non-scaling-stroke;stroke-linejoin:round}
.receive{stroke:#24568a}
.send{stroke:#ad5518}
.traffic small,.connections small,.measured{color:var(--muted);font-size:11px}
.connections{display:grid;grid-auto-rows:minmax(min-content,1fr);margin:0}
.connections>div{display:grid;grid-template-columns:minmax(82px,0.25fr) minmax(0,1fr);align-items:baseline;gap:5px;border-bottom:1px solid var(--line);padding:6px 0}
dt{font-size:12px;font-weight:650}
dd{margin:0;display:flex;align-items:baseline;flex-wrap:wrap;gap:3px 7px}
.good{color:#22563d;background:#e7f5eb}
.warn{color:#703810;background:#fff1dd}
</style>
