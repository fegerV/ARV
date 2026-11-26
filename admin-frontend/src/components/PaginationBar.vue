<script setup lang="ts">
import { ChevronLeft, ChevronRight } from '@lucide/vue'

import { PAGE_SIZES } from '@/composables/useListState'

withDefaults(defineProps<{
  page: number
  totalPages: number
  total: number
  pageSize?: number
  unit?: string
}>(), { pageSize: 0, unit: 'записей' })

const emit = defineEmits<{ change: [page: number]; 'page-size': [size: number] }>()
</script>

<template>
  <div class="pagination-bar">
    <div class="pagination-summary">
      <span>Всего: <strong>{{ total }}</strong> {{ unit }}</span>
      <label v-if="pageSize" class="page-size-field">
        на странице
        <select
          :value="pageSize"
          aria-label="Размер страницы"
          @change="emit('page-size', Number(($event.target as HTMLSelectElement).value))"
        >
          <option v-for="size in PAGE_SIZES" :key="size" :value="size">{{ size }}</option>
        </select>
      </label>
    </div>
    <div class="pagination-controls">
      <button class="icon-button" :disabled="page <= 1" aria-label="Предыдущая страница" @click="emit('change', page - 1)"><ChevronLeft :size="18" /></button>
      <span>Страница <strong>{{ page }}</strong> из {{ Math.max(totalPages, 1) }}</span>
      <button class="icon-button" :disabled="page >= totalPages" aria-label="Следующая страница" @click="emit('change', page + 1)"><ChevronRight :size="18" /></button>
    </div>
  </div>
</template>
