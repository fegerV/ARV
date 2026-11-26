<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { Database, Gauge, Plus, RefreshCw, Server } from '@lucide/vue'
import { reactive, ref } from 'vue'

import AppModal from '@/components/AppModal.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { toast } from '@/composables/useFeedback'
import { api } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { useSessionStore } from '@/stores/session'
import type { StorageConnection } from '@/types'

const session = useSessionStore()
const queryClient = useQueryClient()
const modalOpen = ref(false)
const formError = ref('')
const form = reactive({ name: '', base_path: '', is_default: false })

const connections = useQuery({
  queryKey: ['storage-connections'],
  queryFn: () => api<StorageConnection[]>('/api/storage/connections'),
  staleTime: 30_000,
})

const createConnection = useMutation({
  mutationFn: () => api('/api/storage/connections', {
    method: 'POST',
    body: JSON.stringify({ ...form, provider: 'local_disk', metadata: {} }),
  }),
  onSuccess: async () => {
    modalOpen.value = false
    toast.success('Подключение создано')
    await queryClient.invalidateQueries({ queryKey: ['storage-connections'] })
  },
  onError: (error) => { formError.value = error.message },
})

const testConnection = useMutation({
  mutationFn: (id: number) => api(`/api/storage/connections/${id}/test`, { method: 'POST' }),
  onSuccess: async () => {
    toast.success('Проверка доступности выполнена')
    await queryClient.invalidateQueries({ queryKey: ['storage-connections'] })
  },
  onError: (error) => toast.error(error.message),
})

function openCreate() {
  Object.assign(form, { name: '', base_path: '', is_default: false })
  formError.value = ''
  modalOpen.value = true
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Инфраструктура"
      title="Хранилище"
      description="Подключения, доступность файлов и состояние локальных каталогов."
    >
      <button v-if="session.isSuperAdmin" class="button button-primary" @click="openCreate">
        <Plus :size="17" /> Добавить подключение
      </button>
    </PageHeader>

    <PageState
      v-if="connections.isLoading.value || connections.isError.value"
      :loading="connections.isLoading.value"
      :error="connections.error.value?.message"
      @retry="connections.refetch()"
    />
    <PageState v-else-if="!connections.data.value?.length" empty empty-title="Подключений нет" />
    <section v-else class="storage-grid">
      <article v-for="connection in connections.data.value" :key="connection.id" class="card storage-card">
        <div class="storage-card-top">
          <span class="stat-icon"><Server :size="21" /></span>
          <StatusBadge :status="connection.test_status || (connection.is_active ? 'active' : 'inactive')" />
        </div>
        <h2>{{ connection.name }}</h2>
        <p :title="connection.base_path">{{ connection.base_path }}</p>
        <div class="storage-meta">
          <span><Database :size="15" /> {{ connection.is_default ? 'По умолчанию' : 'Дополнительное' }}</span>
          <span><Gauge :size="15" /> Проверено {{ formatDate(connection.last_tested_at) }}</span>
        </div>
        <button
          v-if="session.isSuperAdmin"
          class="button button-secondary"
          :disabled="testConnection.isPending.value"
          @click="testConnection.mutate(connection.id)"
        >
          <RefreshCw :size="16" :class="{ spin: testConnection.isPending.value }" /> Проверить доступность
        </button>
      </article>
    </section>

    <AppModal
      :open="modalOpen"
      title="Новое подключение"
      description="Локальный каталог на сервере приложения"
      @close="modalOpen = false"
    >
      <form id="storage-form" class="form-grid" @submit.prevent="createConnection.mutate()">
        <div v-if="formError" class="alert alert-error form-group full">{{ formError }}</div>
        <label class="form-group full"><span>Название *</span><input v-model="form.name" class="field" required maxlength="120" /></label>
        <label class="form-group full"><span>Абсолютный путь *</span><input v-model="form.base_path" class="field" required placeholder="/app/storage/content" /></label>
        <label class="switch-row form-group full">
          <span class="switch-copy"><strong>Использовать по умолчанию</strong><span>Новые компании будут использовать это подключение</span></span>
          <input v-model="form.is_default" class="switch" type="checkbox" />
        </label>
      </form>
      <template #footer>
        <button type="button" class="button button-secondary" @click="modalOpen = false">Отмена</button>
        <button form="storage-form" type="submit" class="button button-primary" :disabled="createConnection.isPending.value">
          {{ createConnection.isPending.value ? 'Создаём…' : 'Создать' }}
        </button>
      </template>
    </AppModal>
  </div>
</template>
