<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { AlertTriangle, CheckCircle2, DatabaseBackup, Download, Play, RefreshCw, Trash2 } from '@lucide/vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import SkeletonTable from '@/components/SkeletonTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { api } from '@/lib/api'
import { formatBytes, formatDate } from '@/lib/format'
import type { BackupRecord } from '@/types'

interface BackupStatus {
  status: string
  id?: number
  started_at?: string | null
  finished_at?: string | null
  size_bytes?: number | null
  error_message?: string | null
  trigger?: string | null
}

const queryClient = useQueryClient()
const history = useQuery({
  queryKey: ['backups'],
  queryFn: () => api<BackupRecord[]>('/api/backups/history?limit=100'),
  refetchInterval: 30_000,
  staleTime: 15_000,
})
const status = useQuery({
  queryKey: ['backup-status'],
  queryFn: () => api<BackupStatus>('/api/backups/status'),
  refetchInterval: 60_000,
})

async function refresh() {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ['backups'] }),
    queryClient.invalidateQueries({ queryKey: ['backup-status'] }),
    queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
  ])
}

const run = useMutation({
  mutationFn: () => api('/api/backups/run', { method: 'POST' }),
  onSuccess: async () => {
    toast.success('Задание резервного копирования поставлено в очередь')
    window.setTimeout(() => void refresh(), 1200)
  },
  onError: (error) => toast.error(error.message),
})

const remove = useMutation({
  mutationFn: (id: number) => api(`/api/backups/${id}`, { method: 'DELETE' }),
  onSuccess: async () => { toast.success('Копия удалена'); await refresh() },
  onError: (error) => toast.error(error.message),
})

async function confirmRemove(item: BackupRecord) {
  const accepted = await confirm({
    title: 'Удалить резервную копию?',
    message: `Копия #${item.id} и её файл на удалённом хранилище будут удалены.`,
    confirmLabel: 'Удалить копию',
  })
  if (accepted) await remove.mutateAsync(item.id)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Восстановление"
      title="Резервные копии"
      description="История, ручной запуск и загрузка зашифрованных артефактов."
    >
      <button class="button button-secondary" :disabled="history.isFetching.value" @click="refresh()">
        <RefreshCw :size="16" :class="{ spin: history.isFetching.value }" /> Обновить
      </button>
      <button class="button button-primary" :disabled="run.isPending.value" @click="run.mutate()">
        <Play :size="16" /> {{ run.isPending.value ? 'Запускаем…' : 'Создать копию' }}
      </button>
    </PageHeader>

    <div v-if="status.data.value && status.data.value.status !== 'no_backups'" class="alert page-alert" :class="status.data.value.status === 'completed' ? 'alert-success' : 'alert-error'">
      <span style="display:inline-flex;align-items:center;gap:8px">
        <CheckCircle2 v-if="status.data.value.status === 'completed'" :size="16" />
        <AlertTriangle v-else :size="16" />
        Последняя копия #{{ status.data.value.id }} · {{ status.data.value.status }} · {{ formatDate(status.data.value.started_at) }}
        <template v-if="status.data.value.error_message"> — {{ status.data.value.error_message }}</template>
      </span>
    </div>

    <section class="card">
      <div class="card-header"><div><h2>История копий</h2><p>Последние 100 записей с результатом и триггером запуска</p></div></div>
      <PageState
        v-if="history.isError.value"
        :error="history.error.value?.message"
        @retry="refresh()"
      />
      <PageState
        v-else-if="!history.isLoading.value && !history.data.value?.length"
        empty
        empty-title="Резервных копий пока нет"
      >
        <button class="button button-primary" :disabled="run.isPending.value" @click="run.mutate()">
          <DatabaseBackup :size="16" /> {{ run.isPending.value ? 'Запускаем…' : 'Создать первую' }}
        </button>
      </PageState>
      <div v-else-if="history.data.value" class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Копия</th><th>Тип</th><th>Статус</th><th>Размер</th><th>Путь</th><th>Запущена</th><th></th></tr></thead>
          <tbody>
            <tr v-for="item in history.data.value" :key="item.id">
              <td>
                <div class="cell-main">
                  <span class="cell-avatar"><DatabaseBackup :size="18" /></span>
                  <span class="cell-copy"><strong>#{{ item.id }}</strong><span>{{ item.trigger || 'scheduler' }}</span></span>
                </div>
              </td>
              <td>{{ item.backup_type }}</td>
              <td><StatusBadge :status="item.status" /></td>
              <td class="numeric">{{ formatBytes(item.size_bytes) }}</td>
              <td><span class="truncate-path" :title="item.yd_path || ''">{{ item.yd_path || '—' }}</span></td>
              <td>{{ formatDate(item.started_at) }}</td>
              <td>
                <div class="table-actions">
                  <a class="icon-button" :href="`/api/backups/${item.id}/download`" aria-label="Скачать"><Download :size="16" /></a>
                  <button class="icon-button danger-icon" :disabled="remove.isPending.value" aria-label="Удалить" @click="confirmRemove(item)"><Trash2 :size="16" /></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <SkeletonTable v-if="history.isLoading.value" :rows="7" :columns="7" />
    </section>
  </div>
</template>
