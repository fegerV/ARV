<script setup lang="ts">
import { ArrowDown, ArrowUp, CalendarRange, Play, Plus, RotateCw, Trash2 } from '@lucide/vue'
import { computed, reactive, ref, watch } from 'vue'

import StatusBadge from '@/components/StatusBadge.vue'
import { api } from '@/lib/api'
import type { PlaybackSimulation, RotationDateRule, RotationResponse, VideoItem } from '@/types'

type CalendarDay = {
  date: string
  video_id: number | null
  title: string | null
  source?: 'date_rule' | 'schedule' | 'rotation_rule' | 'active_default' | null
}

const sourceLabels: Record<string, string> = {
  date_rule: 'правило по дате',
  schedule: 'окно показа',
  rotation_rule: 'ротация',
  active_default: 'активное видео',
}

const props = defineProps<{
  contentId: number
  rotation?: RotationResponse
  videos: VideoItem[]
  calendar?: { month: string; days: CalendarDay[] }
  month: string
  busy: string | null
  editable: boolean
}>()

const emit = defineEmits<{
  save: [payload: Record<string, unknown>]
  delete: [id: number]
  month: [value: string]
}>()

const form = reactive({
  rotation_type: 'fixed',
  default_video_id: null as number | null,
  video_sequence: [] as number[],
  date_rules: [] as RotationDateRule[],
  no_repeat_days: 1,
  notify_before_expiry_days: 7,
  random_seed: '',
  cron_expression: '',
  time_of_day: '',
  day_of_week: null as number | null,
  day_of_month: null as number | null,
  is_active: true,
})

watch(() => props.rotation?.schedule, (schedule) => {
  if (!schedule) return
  Object.assign(form, {
    rotation_type: schedule.rotation_type,
    default_video_id: schedule.default_video_id,
    video_sequence: [...schedule.video_sequence],
    date_rules: schedule.date_rules.map((rule) => ({ ...rule })),
    no_repeat_days: schedule.no_repeat_days,
    notify_before_expiry_days: schedule.notify_before_expiry_days,
    random_seed: schedule.random_seed || '',
    cron_expression: schedule.cron_expression || '',
    time_of_day: schedule.time_of_day?.slice(0, 5) || '',
    day_of_week: schedule.day_of_week,
    day_of_month: schedule.day_of_month,
    is_active: schedule.is_active,
  })
}, { immediate: true })

const schedule = computed(() => props.rotation?.schedule || null)
const needsSequence = computed(() => ['daily_cycle', 'weekly_cycle', 'random_daily'].includes(form.rotation_type))
const videoName = (id: number | null | undefined) => props.videos.find((item) => item.id === id)?.title || (id ? `Видео #${id}` : '—')

function toggleVideo(id: number) {
  const index = form.video_sequence.indexOf(id)
  if (index >= 0) form.video_sequence.splice(index, 1)
  else form.video_sequence.push(id)
}

function moveVideo(index: number, delta: number) {
  const target = index + delta
  if (target < 0 || target >= form.video_sequence.length) return
  const [item] = form.video_sequence.splice(index, 1)
  form.video_sequence.splice(target, 0, item)
}

function addRule() {
  form.date_rules.push({ date: '', video_id: props.videos[0]?.id || 0, recurring: false })
}

const simulationAt = ref(new Date().toISOString().slice(0, 16))
const simulationTz = ref(
  Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC',
)
const simulation = ref<PlaybackSimulation | null>(null)
const simulationError = ref('')
const simulationBusy = ref(false)

async function simulate() {
  simulationBusy.value = true
  simulationError.value = ''
  simulation.value = null
  try {
    simulation.value = await api<PlaybackSimulation>(
      `/api/admin-v2/ar-content/${props.contentId}/playback-simulate`,
      {
        method: 'POST',
        body: JSON.stringify({ at: new Date(simulationAt.value).toISOString(), timezone: simulationTz.value }),
      },
    )
  } catch (error) {
    simulationError.value = error instanceof Error ? error.message : 'Не удалось смоделировать воспроизведение'
  } finally {
    simulationBusy.value = false
  }
}

function save() {
  emit('save', {
    rotation_type: form.rotation_type,
    default_video_id: form.default_video_id,
    video_sequence: form.video_sequence,
    date_rules: form.date_rules.filter((rule) => rule.date && rule.video_id),
    no_repeat_days: Number(form.no_repeat_days),
    notify_before_expiry_days: Number(form.notify_before_expiry_days),
    random_seed: form.random_seed || undefined,
    cron_expression: form.cron_expression || undefined,
    time_of_day: form.time_of_day || undefined,
    day_of_week: form.day_of_week,
    day_of_month: form.day_of_month,
    is_active: form.is_active,
  })
}
</script>

<template>
  <section class="card rotation-panel">
    <div class="card-header">
      <div><h2>Ротация видео</h2><p>Какое видео показывать и в какие даты</p></div>
      <div v-if="schedule" class="rotation-header-actions">
        <StatusBadge :status="schedule.is_active ? 'active' : 'inactive'" />
        <button v-if="editable" class="button button-danger" :disabled="busy !== null" @click="emit('delete', schedule.id)"><Trash2 :size="15" /> Удалить</button>
      </div>
    </div>

    <div v-if="!schedule && !busy" class="card-body">
      <p class="form-hint">Расписание ротации ещё не создано. Без него воспроизводится активное видео.</p>
      <button v-if="editable" class="button button-primary" @click="save"><Plus :size="16" /> Создать расписание</button>
    </div>

    <fieldset v-else class="card-body rotation-form readonly-fieldset" :disabled="!editable">
      <div class="form-grid">
        <label class="form-group">
          <span>Тип ротации</span>
          <select v-model="form.rotation_type" class="field">
            <option value="fixed">Фиксированное видео</option>
            <option value="date_specific">По датам</option>
            <option value="daily_cycle">Ежедневный цикл</option>
            <option value="weekly_cycle">Недельный цикл</option>
            <option value="random_daily">Случайное ежедневно</option>
          </select>
        </label>
        <label class="form-group">
          <span>Видео по умолчанию</span>
          <select v-model.number="form.default_video_id" class="field">
            <option :value="null">Не выбрано</option>
            <option v-for="video in videos" :key="video.id" :value="video.id">{{ video.title || `Видео #${video.id}` }}</option>
          </select>
        </label>
        <label class="form-group"><span>Не повторять раньше, чем через (дней)</span><input v-model.number="form.no_repeat_days" class="field" type="number" min="0" max="365" /></label>
        <label class="form-group"><span>Напоминать об окончании подписки (дней)</span><input v-model.number="form.notify_before_expiry_days" class="field" type="number" min="0" max="90" /></label>
      </div>

      <div v-if="form.rotation_type === 'date_specific'" class="rotation-block">
        <div class="rotation-block-head"><strong>Правила по датам</strong><button type="button" class="button button-secondary" @click="addRule"><Plus :size="15" /> Добавить дату</button></div>
        <div v-for="(rule, index) in form.date_rules" :key="index" class="date-rule-row">
          <input v-model="rule.date" class="field" type="date" aria-label="Дата" />
          <select v-model.number="rule.video_id" class="field" aria-label="Видео">
            <option v-for="video in videos" :key="video.id" :value="video.id">{{ video.title || `Видео #${video.id}` }}</option>
          </select>
          <label class="inline-check"><input v-model="rule.recurring" type="checkbox" /> Ежегодно</label>
          <button type="button" class="icon-button danger-icon" aria-label="Удалить правило" @click="form.date_rules.splice(index, 1)"><Trash2 :size="15" /></button>
        </div>
        <p v-if="!form.date_rules.length" class="form-hint">Пока нет правил — будет использовано видео по умолчанию.</p>
      </div>

      <div v-if="needsSequence" class="rotation-block">
        <div class="rotation-block-head"><strong>Последовательность видео</strong><span class="form-hint">Порядок определяет очередь показов</span></div>
        <div class="sequence-list">
          <div v-for="(videoId, index) in form.video_sequence" :key="videoId" class="sequence-row">
            <span class="sequence-index">{{ index + 1 }}</span>
            <span class="cell-copy"><strong>{{ videoName(videoId) }}</strong></span>
            <button type="button" class="icon-button" :disabled="index === 0" aria-label="Выше" @click="moveVideo(index, -1)"><ArrowUp :size="15" /></button>
            <button type="button" class="icon-button" :disabled="index === form.video_sequence.length - 1" aria-label="Ниже" @click="moveVideo(index, 1)"><ArrowDown :size="15" /></button>
            <button type="button" class="icon-button danger-icon" aria-label="Убрать" @click="toggleVideo(videoId)"><Trash2 :size="15" /></button>
          </div>
          <p v-if="!form.video_sequence.length" class="form-hint">Видео не выбраны — будет использован порядок загрузки.</p>
        </div>
        <div class="sequence-add">
          <button
            v-for="video in videos"
            :key="video.id"
            type="button"
            class="filter-chip"
            :class="{ selected: form.video_sequence.includes(video.id) }"
            @click="toggleVideo(video.id)"
          >
            {{ form.video_sequence.includes(video.id) ? '✓' : '+' }} {{ video.title || `Видео #${video.id}` }}
          </button>
        </div>
      </div>

      <div class="rotation-block">
        <div class="rotation-block-head"><strong>Дополнительные параметры</strong></div>
        <div class="form-grid">
          <label class="form-group"><span>Cron-выражение <small class="muted">(зарезервировано)</small></span><input v-model="form.cron_expression" class="field" placeholder="0 9 * * *" /></label>
          <label class="form-group"><span>Время смены</span><input v-model="form.time_of_day" class="field" type="time" /></label>
          <label class="form-group"><span>День недели (0–6)</span><input v-model.number="form.day_of_week" class="field" type="number" min="0" max="6" /></label>
          <label class="form-group"><span>День месяца (1–31)</span><input v-model.number="form.day_of_month" class="field" type="number" min="1" max="31" /></label>
          <label v-if="form.rotation_type === 'random_daily'" class="form-group"><span>Seed случайности</span><input v-model="form.random_seed" class="field" /></label>
        </div>
        <label class="switch-row">
          <span class="switch-copy"><strong>Ротация активна</strong><span>Отключите, чтобы всегда показывать активное видео</span></span>
          <input v-model="form.is_active" class="switch" type="checkbox" />
        </label>
      </div>

      <div v-if="schedule" class="rotation-meta">
        <span>Текущий индекс: <strong>{{ schedule.current_index }}</strong></span>
        <span>Последняя смена: <strong>{{ schedule.last_changed_at || '—' }}</strong></span>
        <span>Следующая смена: <strong>{{ schedule.next_change_at || '—' }}</strong></span>
      </div>

      <div v-if="editable" class="rotation-actions">
        <button class="button button-primary" :disabled="busy !== null" @click="save"><RotateCw :size="16" /> Сохранить ротацию</button>
      </div>
    </fieldset>

    <div v-if="schedule" class="card-body rotation-calendar">
      <div class="card-header compact-header">
        <div><h3><CalendarRange :size="16" /> Календарь показов</h3><p>План на выбранный месяц</p></div>
        <input class="field" type="month" :value="month" @change="emit('month', ($event.target as HTMLInputElement).value)" />
      </div>
      <div class="calendar-grid">
        <div v-for="day in calendar?.days || []" :key="day.date" class="calendar-day" :class="{ assigned: Boolean(day.video_id) }" :title="`${day.date} — ${day.title || 'нет видео'}${day.source ? ` (${sourceLabels[day.source] || day.source})` : ''}`">
          <small>{{ Number(day.date.slice(-2)) }}</small>
          <span>{{ day.title ? day.title.slice(0, 14) : '—' }}</span>
        </div>
      </div>
      <p v-if="!calendar?.days.length" class="form-hint">Календарь пока не сформирован.</p>
    </div>

    <div class="card-body simulator-panel">
      <div class="card-header compact-header">
        <div><h3><Play :size="16" /> Симулятор воспроизведения</h3><p>Проверьте, что покажет старый QR-код в выбранное время.</p></div>
      </div>
      <div class="toolbar simulator-controls">
        <label class="form-group"><span>Дата и время</span><input v-model="simulationAt" class="field" type="datetime-local" /></label>
        <label class="form-group"><span>Часовой пояс (IANA)</span><input v-model="simulationTz" class="field" type="text" placeholder="Europe/Moscow" /></label>
        <button class="button button-primary" :disabled="simulationBusy" @click="simulate"><Play :size="15" /> Смоделировать</button>
      </div>
      <p v-if="simulationError" class="alert alert-error">{{ simulationError }}</p>
      <div v-if="simulation" class="simulator-result">
        <div class="simulator-result-head">
          <strong>{{ simulation.filename || 'Видео не выбрано' }}</strong>
          <StatusBadge :status="simulation.source ? 'active' : 'inactive'" />
        </div>
        <div class="simulator-facts">
          <span>Момент: {{ simulation.at }} ({{ simulation.timezone }})</span>
          <span>Правило: {{ sourceLabels[simulation.source || ''] || simulation.source || 'нет' }}</span>
          <span>Действует ещё: {{ simulation.expires_in === null ? 'без срока' : `${simulation.expires_in} дн.` }}</span>
        </div>
        <ul class="simulator-reasons">
          <li v-for="reason in simulation.explanations" :key="reason">{{ reason }}</li>
        </ul>
        <p class="form-hint">Состояние объекта не изменено: счётчик ротации и манифест остались прежними.</p>
      </div>
    </div>
  </section>
</template>
