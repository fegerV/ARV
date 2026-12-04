<script setup lang="ts">
import { AlertCircle, CheckCircle2, Info, X } from '@lucide/vue'

import { toasts } from '@/composables/useFeedback'
</script>

<template>
  <Teleport to="body">
    <div class="toast-host" aria-live="polite">
      <TransitionGroup name="toast">
        <div v-for="item in toasts" :key="item.id" class="toast" :class="item.kind" :role="item.kind === 'error' ? 'alert' : 'status'">
          <CheckCircle2 v-if="item.kind === 'success'" :size="17" />
          <AlertCircle v-else-if="item.kind === 'error'" :size="17" />
          <Info v-else :size="17" />
          <span>{{ item.text }}</span>
          <button type="button" aria-label="Закрыть" @click="toasts.splice(toasts.indexOf(item), 1)"><X :size="14" /></button>
        </div>
      </TransitionGroup>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-leave-active { transition: opacity .18s ease, transform .18s ease; }
.toast-leave-to { opacity: 0; transform: translateX(12px); }
</style>
