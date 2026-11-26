<script setup lang="ts">
import { X } from '@lucide/vue'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = withDefaults(defineProps<{
  open: boolean
  title: string
  description?: string
  wide?: boolean
}>(), { description: '', wide: false })

const emit = defineEmits<{ close: [] }>()
const panel = ref<HTMLElement | null>(null)

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && props.open) emit('close')
}

watch(() => props.open, (open) => {
  document.body.style.overflow = open ? 'hidden' : ''
  if (open) {
    window.setTimeout(() => {
      panel.value?.querySelector<HTMLElement>('input, select, textarea, button')?.focus()
    }, 0)
  }
})

onMounted(() => window.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = ''
})
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="modal-backdrop" @mousedown.self="emit('close')">
      <div ref="panel" class="modal card" :class="{ 'modal-wide': wide }" role="dialog" aria-modal="true" :aria-label="title">
        <div class="card-header">
          <div>
            <h2>{{ title }}</h2>
            <p v-if="description">{{ description }}</p>
          </div>
          <button type="button" class="icon-button" aria-label="Закрыть" @click="emit('close')"><X :size="18" /></button>
        </div>
        <div class="card-body"><slot /></div>
        <div v-if="$slots.footer" class="modal-actions"><slot name="footer" /></div>
      </div>
    </div>
  </Teleport>
</template>
