<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { RefreshCw, Search, Terminal } from '@lucide/vue'
import { computed, ref } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import { toast } from '@/composables/useFeedback'
import { api, query } from '@/lib/api'
import type { LogResponse } from '@/types'

const lines = ref(500)
const level = ref('')
const search = ref('')

const logs = useQuery({
  queryKey: computed(() => ['logs', lines.value]),
  queryFn: () => api<LogResponse>(`/api/admin/logs${query({ lines: lines.value })}`),
  refetchInterval: 30_000,
  staleTime: 15_000,
})

const visible = computed(() => {
  const term = search.value.toLowerCase().trim()
  return (logs.data.value?.items || []).filter(
    (item) => (!level.value || item.level === level.value) && (!term || item.text.toLowerCase().includes(term)),
  )
})

async function copyLine(value: string) {
  try {
    await navigator.clipboard.writeText(value)
    toast.info('Строка скопирована')
  } catch {
    toast.error('Не удалось скопировать строку')
  }
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Диагностика"
      title="Журнал системы"
      description="Последние записи приложения с быстрым поиском по ошибкам и request ID."
    >
      <select v-model="lines" class="field period-select" aria-label="Количество строк">
        <option :value="200">200 строк</option>
        <option :value="500">500 строк</option>
        <option :value="1000">1000 строк</option>
      </select>
      <button class="button button-secondary" :disabled="logs.isFetching.value" @click="logs.refetch()">
        <RefreshCw :size="16" :class="{ spin: logs.isFetching.value }" /> Обновить
      </button>
    </PageHeader>

    <div class="log-summary">
      <span v-for="(count, name) in logs.data.value?.summary || {}" :key="name" class="filter-chip">{{ name }}: <strong>{{ count }}</strong></span>
    </div>

    <div class="toolbar">
      <label class="search-field"><Search :size="18" /><input v-model="search" placeholder="Поиск в загруженных строках" /></label>
      <select v-model="level">
        <option value="">Все уровни</option>
        <option value="error">Ошибки</option>
        <option value="warning">Предупреждения</option>
        <option value="access">Access</option>
        <option value="noise">Шум</option>
      </select>
      <span class="toolbar-count">Показано {{ visible.length }} из {{ logs.data.value?.count || 0 }}</span>
    </div>

    <section class="card log-card">
      <div class="card-header">
        <div>
          <h2><Terminal :size="17" /> {{ logs.data.value?.source_label || 'Лог приложения' }}</h2>
          <p>{{ logs.data.value?.source || 'Источник определяется сервером' }}</p>
        </div>
      </div>
      <PageState
        v-if="logs.isLoading.value || logs.isError.value"
        :loading="logs.isLoading.value"
        :error="logs.error.value?.message"
        @retry="logs.refetch()"
      />
      <PageState v-else-if="!visible.length" empty empty-title="Строки не найдены" />
      <pre v-else class="code-block"><button
        v-for="(item, index) in visible"
        :key="index"
        type="button"
        class="log-line"
        :class="`log-${item.level}`"
        title="Нажмите, чтобы скопировать"
        @click="copyLine(item.raw_text || item.text)"
      >{{ item.text }}</button></pre>
    </section>
  </div>
</template>
