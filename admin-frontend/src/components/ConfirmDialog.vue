<script setup lang="ts">
import { AlertTriangle } from '@lucide/vue'
import { onBeforeUnmount, onMounted } from 'vue'

import { confirmState, settleConfirm } from '@/composables/useFeedback'

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && confirmState.open) settleConfirm(false)
}

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <div v-if="confirmState.open" class="modal-backdrop" @mousedown.self="settleConfirm(false)" @keydown.esc="settleConfirm(false)">
      <div class="modal card" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
        <div class="confirm-body">
          <span class="confirm-icon"><AlertTriangle :size="22" /></span>
          <div>
            <h2 id="confirm-title">{{ confirmState.title }}</h2>
            <p>{{ confirmState.message }}</p>
          </div>
        </div>
        <div class="modal-actions">
          <button type="button" class="button button-secondary" @click="settleConfirm(false)">Отмена</button>
          <button type="button" class="button" :class="confirmState.danger ? 'button-danger' : 'button-primary'" @click="settleConfirm(true)">
            {{ confirmState.confirmLabel }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>
