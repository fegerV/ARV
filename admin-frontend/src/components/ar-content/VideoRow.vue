<script setup lang="ts">
import {
  CalendarClock, Check, ChevronDown, CirclePlay, RefreshCw, Trash2,
} from '@lucide/vue'
import { computed, ref } from 'vue'

import ScheduleEditor from '@/components/ar-content/ScheduleEditor.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { formatDate } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import type { VideoItem } from '@/types'

type SchedulePayload = { start_time: string; end_time: string; description?: string }

const props = defineProps<{ video: VideoItem; activeVideoId: number | null; busy: string | null; editable: boolean }>()
const emit = defineEmits<{
  active: [id: number]
  rotation: [payload: { id: number; type: string }]
  subscription: [payload: { id: number; value: string }]
  enabled: [payload: { id: number; value: boolean }]
  thumbnail: [id: number]
  remove: [id: number]
  'create-schedule': [payload: { id: number; data: SchedulePayload }]
  'update-schedule': [payload: { id: number; scheduleId: number; data: SchedulePayload }]
  'delete-schedule': [payload: { id: number; scheduleId: number }]
}>()

const expanded = ref(false)
const customDate = ref('')

const rotationType = computed({
  get: () => props.video.rotation_type || 'none',
  set: (value: string) => emit('rotation', { id: props.video.id, type: value }),
})

function applyDate() {
  if (!customDate.value) return
  emit('subscription', { id: props.video.id, value: new Date(`${customDate.value}T23:59:59`).toISOString() })
}
</script>

<template>
  <article class="video-card" :class="{ 'is-active': video.is_active }">
    <div class="video-card-head">
      <span class="video-thumb">
        <img v-if="video.preview_url" :src="video.preview_url" alt="" @error="onPreviewError" />
        <CirclePlay v-else :size="22" />
      </span>
      <div class="cell-copy video-title">
        <strong>{{ video.title || `Видео #${video.id}` }}</strong>
        <span>ID {{ video.id }} · {{ video.schedules_count }} расписаний</span>
      </div>
      <span v-if="video.id === activeVideoId" class="mini-label"><Check :size="12" /> Активное</span>
      <StatusBadge :status="video.status" />
      <button class="icon-button" :aria-label="expanded ? 'Скрыть расписание' : 'Показать расписание'" @click="expanded = !expanded">
        <ChevronDown :size="17" :style="{ transform: expanded ? 'rotate(180deg)' : '' }" />
      </button>
    </div>

    <div class="video-facts">
      <span><CalendarClock :size="14" /> Подписка до {{ formatDate(video.subscription_end) }}</span>
      <span v-if="video.days_remaining !== null">{{ video.days_remaining > 0 ? `осталось ${video.days_remaining} дн.` : 'срок истёк' }}</span>
    </div>

    <div v-if="editable" class="video-controls">
      <button class="button button-secondary" :disabled="busy !== null || video.id === activeVideoId" @click="emit('active', video.id)">
        <CirclePlay :size="15" /> Активное
      </button>
      <label class="video-control-label">Ротация
        <select v-model="rotationType" class="field" :disabled="busy !== null">
          <option value="none">Нет</option>
          <option value="sequential">Последовательная</option>
          <option value="cyclic">Циклическая</option>
        </select>
      </label>
      <label class="video-control-label">Подписка
        <select class="field" :disabled="busy !== null" @change="emit('subscription', { id: video.id, value: ($event.target as HTMLSelectElement).value })">
          <option value="">Выберите срок…</option>
          <option value="1y">1 год</option>
          <option value="2y">2 года</option>
        </select>
      </label>
      <label class="video-control-label">Дата окончания
        <input v-model="customDate" class="field" type="date" />
      </label>
      <button class="button button-secondary" :disabled="!customDate || busy !== null" @click="applyDate">Применить дату</button>
      <label class="switch-row compact-switch">
        <span class="switch-copy"><strong>В ротации</strong></span>
        <input class="switch" type="checkbox" :checked="video.is_active" :disabled="busy !== null" @change="emit('enabled', { id: video.id, value: ($event.target as HTMLInputElement).checked })" />
      </label>
      <button class="icon-button" :disabled="busy !== null" aria-label="Пересоздать превью" @click="emit('thumbnail', video.id)"><RefreshCw :size="16" /></button>
      <button class="icon-button danger-icon" :disabled="busy !== null" aria-label="Удалить видео" @click="emit('remove', video.id)"><Trash2 :size="16" /></button>
    </div>

    <ScheduleEditor
      v-if="expanded"
      :video="video"
      :busy="busy"
      :editable="editable"
      @create="emit('create-schedule', { id: video.id, data: $event })"
      @update="emit('update-schedule', { id: video.id, scheduleId: $event.id, data: $event.data })"
      @delete="emit('delete-schedule', { id: video.id, scheduleId: $event })"
    />
  </article>
</template>
