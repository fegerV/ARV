<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ status?: string | null }>()
const normalized = computed(() => (props.status || 'unknown').toLowerCase())
const labels: Record<string, string> = {
  active: 'Активно', ready: 'Готово', success: 'Успешно', uploaded: 'Загружено',
  inactive: 'Неактивно', pending: 'Ожидание', processing: 'Обработка', running: 'Выполняется',
  failed: 'Ошибка', error: 'Ошибка', low_quality: 'Низкое качество', no_backups: 'Нет копий',
  archived: 'В архиве', draft: 'Черновик', revoked: 'Отозван', expired: 'Истёк',
  scheduled: 'Запланировано', completed: 'Завершено',
}
</script>

<template>
  <span class="status-badge" :class="`status-${normalized}`">
    <span class="status-dot" />{{ labels[normalized] || status || 'Неизвестно' }}
  </span>
</template>
