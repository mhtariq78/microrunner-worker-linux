<script setup>
import {ref,nextTick} from 'vue';
const dialog=ref(null), iface=ref(null), mode=ref(''), address=ref(''), prefix=ref(''), gateway=ref(''), dns=ref(''), ssid=ref('');
async function open(item){
 iface.value=item;
 mode.value='';address.value='';prefix.value='';gateway.value='';dns.value='';ssid.value='';
 await nextTick();
 if(!dialog.value.open) dialog.value.showModal();
}
defineExpose({open});
</script>

<template>
<dialog ref="dialog" aria-labelledby="network-interface-title" class="interface-dialog">
 <form method="dialog">
  <div class="surface-heading">
   <h3 id="network-interface-title">Network settings: {{iface?.name}}</h3>
   <button type="submit" class="secondary" autofocus>Close</button>
  </div>
  <p class="note">Link: {{iface?.link ?? 'Unknown'}}. Current IPv4: {{iface?.ipv4?.length ? iface.ipv4.join(', ') : 'Not assigned'}}.</p>
 </form>
 <form class="fields" @submit.prevent>
  <label><span>IPv4 assignment</span><select v-model="mode"><option value="">Choose an IPv4 mode</option><option value="dhcp">Automatic (DHCP)</option><option value="static">Manual (static)</option></select></label>
  <template v-if="mode==='static'">
   <label><span>IPv4 address</span><input v-model="address" placeholder="192.168.1.20" inputmode="decimal" maxlength="15"></label>
   <label><span>Prefix length</span><input v-model="prefix" type="number" min="1" max="32" placeholder="24"></label>
   <label><span>Default gateway</span><input v-model="gateway" placeholder="192.168.1.1" inputmode="decimal" maxlength="15"></label>
   <label><span>DNS servers</span><input v-model="dns" placeholder="Comma-separated addresses" maxlength="120"></label>
  </template>
  <template v-if="iface?.wireless===true">
   <label><span>Wi-Fi network (SSID)</span><input v-model="ssid" maxlength="32" placeholder="Enter a network name"></label>
   <p class="note">Wi-Fi scanning and joining are not connected in this build. No password is collected.</p>
  </template>
  <p class="note">Preview only. Nothing entered here is saved or applied.</p>
  <button type="submit" disabled>Apply settings</button>
 </form>
</dialog>
</template>

<style scoped>
.interface-dialog{width:min(32rem,calc(100% - 2rem));max-height:calc(100% - 2rem);padding:1rem;border:1px solid var(--line,#a8acb2);border-radius:.5rem;color:inherit;background:var(--surface,Canvas);overflow:auto}
.interface-dialog::backdrop{background:rgba(18,24,29,.55)}
.interface-dialog .fields{gap:.55rem}
</style>
