<script setup>
defineProps({label:{type:String,required:true},disabled:Boolean});
</script>
<template>
 <button class="secondary pane-icon-action" type="button" :aria-label="label" :title="label" :disabled="disabled">
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 11a8 8 0 1 0-2 6 M20 4v7h-7"/></svg>
 </button>
</template>
