<script setup>
defineProps({ label:{type:String,default:'Grid filters'} });
</script>
<template>
 <div class="grid-toolbar" role="group" :aria-label="label">
  <div class="grid-filters"><slot /></div>
  <div v-if="$slots.actions" class="grid-tools"><slot name="actions" /></div>
 </div>
</template>
