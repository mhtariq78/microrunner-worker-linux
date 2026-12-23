<script setup>
defineProps({ label:{type:String,default:'Grid actions'} });
</script>
<template>
 <footer class="grid-footer" :aria-label="label">
  <div class="grid-summary" role="status"><slot /></div>
  <div v-if="$slots.actions" class="grid-actions"><slot name="actions" /></div>
 </footer>
</template>
