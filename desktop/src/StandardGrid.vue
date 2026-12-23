<script setup>
defineProps({ label:{type:String,required:true} });
</script>
<template>
 <div class="standard-grid" tabindex="0" role="region" :aria-label="label">
  <slot />
 </div>
</template>
