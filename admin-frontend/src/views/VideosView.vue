<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  CalendarClock, ExternalLink, Film, Link2, RotateCcw, Search, Trash2, Video,
} from '@lucide/vue'
import { computed } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { useListState } from '@/composables/useListState'
import { api, query } from '@/lib/api'
import { formatBytes, formatDate } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import { useSessionStore } from '@/stores/session'
import type { Paginated, VideoLibraryItem } from '@/types'

const session = useSessionStore()
const queryClient = useQueryClient()
const list = useListState({
  filters: { search: '', status: '', in_use: '' },
  searchKeys: ['search'],
})
const { filters, params, setFilter, setPage, setPageSize, reset } = list
const usageOnly = computed({
  get: () => filters.in_use === 'true',
  set: (value: boolean) => setFilter('in_use', value ? 'true' : ''),
})

const videos = useQuery({
  queryKey: ['video-library', params.value],
  queryFn: () => api<Paginated<VideoLibraryItem>>(`/api/admin-v2/videos${query(params.value)}`),
  placeholderData: (previous) => previous,
})

const items = computed(() => videos.data.value?.items || [])

const remove = useMutation({
  mutationFn: (id: number) => api(`/api/videos/videos/${id}?force=true`, { method: 'DELETE' }),
  onSuccess: async () => {
    toast.success('Видео удалено')
    await queryClient.invalidateQueries({ queryKey: ['video-library'] })
    await queryClient.invalidateQueries({ queryKey: ['ar-videos'] })
    await queryClient.invalidateQueries({ queryKey: ['ar-content'] })
  },
  onError: (error) => toast.error(error instanceof Error ? error.message : 'Не удалось удалить видео'),
})

async function removeVideo(item: VideoLibraryItem) {
  const usage: string[] = []
  if (item.is_active) usage.push('video является активной историей')
  if (item.schedules_count) usage.push(`${item.schedules_count} расписание(й) показа`)
  if (item.rotation_count) usage.push(`${item.rotation_count} правило(а) ротации`)
  const accepted = await confirm({
    title: 'Удалить видео?',
    message: item.in_use
      ? `«${item.filename}» используется: ${usage.join(', ')}. Видео будет отвязано от активной истории и правил ротации, затем удалено.`
      : `«${item.filename}» будет удалено без возможности восстановления.`,
    confirmLabel: 'Удалить видео',
    danger: true,
  })
  if (accepted) await remove.mutateAsync(item.id)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Медиатека"
      title="Видеотека"
      description="Все видеоматериалы, их технические параметры и использование в AR-объектах."
    />

    <div class="toolbar">
      <label class="search-field"><Search :size="18" /><input v-model="filters.search" placeholder="Файл, заказ или клиент" /></label>
      <select :value="filters.status" @change="setFilter('status', ($event.target as HTMLSelectElement).value)">
        <option value="">Все статусы</option>
        <option value="uploaded">Загружено</option>
        <option value="processing">Обработка</option>
        <option value="ready">Готово</option>
        <option value="failed">Ошибка</option>
      </select>
      <label class="switch-inline"><input v-model="usageOnly" type="checkbox" /> Только используемые</label>
      <button type="button" class="button button-ghost" @click="reset()"><RotateCcw :size="14" /> Сбросить</button>
    </div>

    <section class="card">
      <PageState v-if="videos.isError.value" :error="videos.error.value?.message" @retry="videos.refetch()" />
      <PageState
        v-else-if="!videos.isLoading.value && !items.length"
        empty
        empty-title="Видео не найдены"
        empty-text="Измените фильтры или загрузите видео в карточке AR-объекта."
      />
      <template v-else-if="videos.data.value">
        <div class="video-library">
          <article v-for="item in items" :key="item.id" class="video-card">
            <div class="video-card-preview">
              <img v-if="item.preview_url" :src="item.preview_url" :alt="item.filename" @error="onPreviewError" />
              <Film v-else :size="32" />
              <span v-if="item.is_active" class="video-card-active">Активная история</span>
            </div>
            <div class="video-card-body">
              <div class="video-card-head">
                <strong :title="item.filename">{{ item.filename }}</strong>
                <StatusBadge :status="item.status" />
              </div>
              <div class="video-card-facts">
                <span><Link2 :size="13" /> {{ item.order_number || `Объект #${item.ar_content_id}` }}</span>
                <span v-if="item.customer_name">{{ item.customer_name }}</span>
                <span v-if="item.duration">{{ item.duration }} с</span>
                <span v-if="item.width && item.height">{{ item.width }}×{{ item.height }}</span>
                <span v-if="item.size_bytes">{{ formatBytes(item.size_bytes) }}</span>
                <span v-if="item.mime_type">{{ item.mime_type }}</span>
                <span v-if="item.subscription_end">Действует до {{ formatDate(item.subscription_end) }}</span>
              </div>
              <div class="video-card-usage">
                <span><CalendarClock :size="13" /> {{ item.schedules_count }} окно(а) показа</span>
                <span><Video :size="13" /> {{ item.rotation_count }} правило(а) ротации</span>
              </div>
              <div class="video-card-actions">
                <RouterLink class="button button-secondary" :to="`/content/${item.ar_content_id}`">Открыть объект</RouterLink>
                <a v-if="item.video_url" class="button button-ghost" :href="item.video_url" target="_blank"><ExternalLink :size="14" /> Файл</a>
                <button
                  v-if="session.hasPermission('video.manage')"
                  class="button button-danger"
                  :disabled="remove.isPending.value"
                  @click="removeVideo(item)"
                >
                  <Trash2 :size="14" /> Удалить
                </button>
              </div>
            </div>
          </article>
        </div>
        <PaginationBar
          :page="videos.data.value.page"
          :total-pages="videos.data.value.total_pages"
          :total="videos.data.value.total"
          :page-size="videos.data.value.page_size"
          unit="видео"
          @change="setPage"
          @page-size="setPageSize"
        />
      </template>
    </section>
  </div>
</template>
