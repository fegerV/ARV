<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { Bell, Check, CheckCheck, RefreshCw, Trash2 } from '@lucide/vue'
import { computed, ref } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { api } from '@/lib/api'
import { formatDate } from '@/lib/format'
import type { NotificationItem, Paginated } from '@/types'

const queryClient = useQueryClient()
const filter = ref<'all' | 'unread'>('all')

const notifications = useQuery({
  queryKey: ['notifications'],
  queryFn: () => api<Paginated<NotificationItem>>('/api/notifications?limit=100'),
  refetchInterval: 60_000,
})

const items = computed(() => {
  const all = notifications.data.value?.items || []
  return filter.value === 'unread' ? all.filter((item) => !item.is_read) : all
})
const unreadCount = computed(() => (notifications.data.value?.items || []).filter((item) => !item.is_read).length)

async function refresh() {
  await queryClient.invalidateQueries({ queryKey: ['notifications'] })
}

const markAll = useMutation({
  mutationFn: () => api('/api/notifications/mark-all-read', { method: 'POST' }),
  onSuccess: async () => { toast.success('Все уведомления прочитаны'); await refresh() },
  onError: (error) => toast.error(error.message),
})

const markOne = useMutation({
  mutationFn: (id: number) => api('/api/notifications/mark-read', {
    method: 'POST',
    body: JSON.stringify([id]),
  }),
  onSuccess: async () => { await refresh() },
  onError: (error) => toast.error(error.message),
})

const remove = useMutation({
  mutationFn: (id: number) => api(`/api/notifications/${id}`, { method: 'DELETE' }),
  onSuccess: async () => { toast.success('Уведомление удалено'); await refresh() },
  onError: (error) => toast.error(error.message),
})

async function confirmRemove(item: NotificationItem) {
  const accepted = await confirm({
    title: 'Удалить уведомление?',
    message: item.title,
    confirmLabel: 'Удалить',
  })
  if (accepted) await remove.mutateAsync(item.id)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="События платформы"
      title="Уведомления"
      description="Системные события, предупреждения и результаты фоновых операций."
    >
      <button class="button button-secondary" :disabled="notifications.isFetching.value" @click="refresh()">
        <RefreshCw :size="16" :class="{ spin: notifications.isFetching.value }" /> Обновить
      </button>
      <button class="button button-primary" :disabled="markAll.isPending.value || !unreadCount" @click="markAll.mutate()">
        <CheckCheck :size="16" /> Прочитать все
      </button>
    </PageHeader>

    <div class="tabs" role="tablist">
      <button type="button" class="tab" :class="{ active: filter === 'all' }" @click="filter = 'all'">Все</button>
      <button type="button" class="tab" :class="{ active: filter === 'unread' }" @click="filter = 'unread'">
        Непрочитанные <span v-if="unreadCount" class="tab-count">{{ unreadCount }}</span>
      </button>
    </div>

    <section class="card">
      <PageState
        v-if="notifications.isLoading.value || notifications.isError.value"
        :loading="notifications.isLoading.value"
        :error="notifications.error.value?.message"
        @retry="refresh()"
      />
      <PageState
        v-else-if="!items.length"
        empty
        :empty-title="filter === 'unread' ? 'Непрочитанных нет' : 'Новых событий нет'"
        empty-text="Важные системные уведомления появятся здесь."
      />
      <div v-else class="notification-list">
        <article v-for="item in items" :key="item.id" :class="{ unread: !item.is_read }">
          <span class="notification-icon"><Bell :size="18" /></span>
          <div>
            <div class="notification-title"><strong>{{ item.title }}</strong><span>{{ formatDate(item.created_at) }}</span></div>
            <p>{{ item.message }}</p>
            <small>{{ item.type.replaceAll('_', ' ') }}</small>
          </div>
          <div class="table-actions">
            <button v-if="!item.is_read" class="icon-button" :disabled="markOne.isPending.value || remove.isPending.value" aria-label="Отметить прочитанным" @click="markOne.mutate(item.id)"><Check :size="16" /></button>
            <button class="icon-button danger-icon" :disabled="remove.isPending.value || markOne.isPending.value" aria-label="Удалить" @click="confirmRemove(item)"><Trash2 :size="16" /></button>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>
