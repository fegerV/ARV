<script setup lang="ts">
import { CalendarPlus, Pencil, Plus, Trash2, X } from '@lucide/vue'
import { ref, watch } from 'vue'

import StatusBadge from '@/components/StatusBadge.vue'
import { formatDate } from '@/lib/format'
import type { VideoItem } from '@/types'

type Payload = { start_time: string; end_time: string; description?: string }

const props = defineProps<{ video: VideoItem; busy: string | null; editable: boolean }>()
const emit = defineEmits<{
  create: [payload: Payload]
  update: [payload: { id: number; data: Payload }]
  delete: [id: number]
}>()

const open = ref(false)
const editingId = ref<number | null>(null)
const start = ref('')
const end = ref('')
const description = ref('')
const error = ref('')

watch(() => props.video.id, () => {
  open.value = false
  editingId.value = null
})

function toInput(iso: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

function startCreate() {
  editingId.value = null
  start.value = ''
  end.value = ''
  description.value = ''
  error.value = ''
  open.value = true
}

function startEdit(item: VideoItem['schedules_summary'][number]) {
  editingId.value = item.id
  start.value = toInput(item.start_time)
  end.value = toInput(item.end_time)
  description.value = item.description || ''
  error.value = ''
  open.value = true
}

function submit() {
  if (!start.value || !end.value) {
    error.value = 'Укажите начало и окончание окна показа'
    return
  }
  const payload: Payload = {
    start_time: new Date(start.value).toISOString(),
    end_time: new Date(end.value).toISOString(),
    description: description.value.trim() || undefined,
  }
  if (payload.start_time >= payload.end_time) {
    error.value = 'Окончание должно быть позже начала'
    return
  }
  if (editingId.value !== null) emit('update', { id: editingId.value, data: payload })
  else emit('create', payload)
  open.value = false
}
</script>

<template>
  <div class="schedule-wrap">
    <div class="schedule-head">
      <span>{{ video.schedules_count ? `${video.schedules_count} ок(а) показа` : 'Расписание не задано' }}</span>
      <button v-if="editable" type="button" class="button button-secondary" @click="startCreate"><Plus :size="15" /> Добавить окно</button>
    </div>

    <div v-if="video.schedules_summary.length" class="schedule-list">
      <article v-for="item in video.schedules_summary" :key="item.id" class="schedule-row">
        <CalendarPlus :size="17" />
        <div class="cell-copy">
          <strong>{{ formatDate(item.start_time) }} → {{ formatDate(item.end_time) }}</strong>
          <span>{{ item.description || 'Окно показа без описания' }}</span>
        </div>
        <StatusBadge :status="item.status" />
        <button v-if="editable" type="button" class="icon-button" aria-label="Изменить" @click="startEdit(item)"><Pencil :size="15" /></button>
        <button v-if="editable" type="button" class="icon-button danger-icon" :disabled="busy !== null" aria-label="Удалить" @click="emit('delete', item.id)"><Trash2 :size="15" /></button>
      </article>
    </div>

    <div v-if="open" class="schedule-form">
      <div class="schedule-form-head">
        <strong>{{ editingId ? 'Изменить окно показа' : 'Новое окно показа' }}</strong>
        <button type="button" class="icon-button" aria-label="Закрыть" @click="open = false"><X :size="15" /></button>
      </div>
      <div class="schedule-form-grid">
        <label class="form-group"><span>Начало</span><input v-model="start" class="field" type="datetime-local" /></label>
        <label class="form-group"><span>Окончание</span><input v-model="end" class="field" type="datetime-local" /></label>
        <label class="form-group full"><span>Описание</span><input v-model="description" class="field" maxlength="500" placeholder="Например, летняя кампания" /></label>
      </div>
      <p v-if="error" class="form-hint error-text">{{ error }}</p>
      <div class="schedule-form-actions">
        <button type="button" class="button button-secondary" @click="open = false">Отмена</button>
        <button type="button" class="button button-primary" :disabled="busy !== null" @click="submit">Сохранить окно</button>
      </div>
    </div>
  </div>
</template>
