<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { AlertTriangle, CalendarDays, ExternalLink, Film, RotateCcw } from '@lucide/vue'
import { computed, ref } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import { api, query } from '@/lib/api'
import { useSessionStore } from '@/stores/session'
import type { CalendarEvent } from '@/types'

const session = useSessionStore()
const today = new Date().toISOString().slice(0, 10)
const inWeek = new Date(Date.now() + 7 * 86_400_000).toISOString().slice(0, 10)
const from = ref(today)
const to = ref(inWeek)
const projectId = ref('')
const timezone = ref(Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC')
const applied = ref({ from: today, to: inWeek, project_id: '', timezone: timezone.value })
const rangeError = ref('')

const projects = useQuery({
  queryKey: ['calendar-projects'],
  queryFn: () => api<{ items: Array<{ id: number; name: string }> }>('/api/admin-v2/options/projects'),
  enabled: session.loaded,
})

const events = useQuery({
  queryKey: ['calendar-events', applied.value],
  queryFn: () => api<{ events: CalendarEvent[] }>(`/api/admin-v2/calendar/events${query(applied.value)}`),
  enabled: session.loaded,
  retry: false,
})

const grouped = computed(() => {
  const days = new Map<string, CalendarEvent[]>()
  for (const event of events.data.value?.events || []) {
    const list = days.get(event.date) || []
    list.push(event)
    days.set(event.date, list)
  }
  return [...days.entries()].map(([date, items]) => ({ date, items }))
})

const warningCount = computed(() =>
  (events.data.value?.events || []).filter((event) => event.warnings.length).length,
)

function apply() {
  if (!from.value || !to.value) {
    rangeError.value = 'Укажите обе даты периода'
    return
  }
  if (from.value > to.value) {
    rangeError.value = 'Дата начала позже даты окончания — период не применён'
    return
  }
  rangeError.value = ''
  applied.value = {
    from: from.value,
    to: to.value,
    project_id: projectId.value,
    timezone: timezone.value || 'UTC',
  }
}

function reset() {
  from.value = today
  to.value = inWeek
  projectId.value = ''
  timezone.value = Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  rangeError.value = ''
  apply()
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Планирование"
      title="Календарь историй"
      description="Что и когда покажет сервер для каждого портрета. Данные берутся из того же механизма, что и воспроизведение."
    >
      <button class="button button-secondary" type="button" @click="reset()"><RotateCcw :size="15" /> Сегодня</button>
    </PageHeader>

    <div class="toolbar">
      <label class="form-group"><span>С</span><input v-model="from" class="field" type="date" @input="rangeError = ''" /></label>
      <label class="form-group"><span>По</span><input v-model="to" class="field" type="date" @input="rangeError = ''" /></label>
      <label class="form-group"><span>Проект</span>
        <select v-model="projectId" class="field">
          <option value="">Все проекты</option>
          <option v-for="project in projects.data.value?.items || []" :key="project.id" :value="project.id">{{ project.name }}</option>
        </select>
      </label>
      <label class="form-group"><span>Часовой пояс</span><input v-model="timezone" class="field" type="text" /></label>
      <button class="button button-primary" type="button" @click="apply"><CalendarDays :size="15" /> Показать</button>
    </div>

    <p v-if="rangeError" class="alert alert-error" role="alert"><AlertTriangle :size="15" /> {{ rangeError }}</p>
    <p v-if="warningCount" class="alert alert-warning"><AlertTriangle :size="15" /> {{ warningCount }} событий с предупреждениями: конфликтующие окна или истекающая подписка.</p>

    <section class="card">
      <PageState v-if="events.isLoading.value" loading />
      <PageState v-else-if="events.isError.value" :error="events.error.value?.message" @retry="events.refetch()" />
      <PageState
        v-else-if="!events.isLoading.value && !grouped.length"
        empty
        empty-title="Событий нет"
        empty-text="На выбранный период запланированных историй не найдено."
      />
      <div v-else class="calendar-events">
        <section v-for="day in grouped" :key="day.date" class="calendar-event-day">
          <h2>{{ day.date }}</h2>
          <article v-for="(event, index) in day.items" :key="`${event.content_id}-${index}`" class="calendar-event">
            <div class="calendar-event-icon"><Film :size="17" /></div>
            <div class="calendar-event-main">
              <strong>{{ event.filename || 'Видео не выбрано' }}</strong>
              <span>Заказ {{ event.order_number }} · {{ event.source || 'нет правила' }}</span>
              <span v-for="warning in event.warnings" :key="warning" class="calendar-warning"><AlertTriangle :size="12" /> {{ warning }}</span>
            </div>
            <RouterLink class="button button-secondary" :to="`/content/${event.content_id}`"><ExternalLink :size="14" /> Объект</RouterLink>
          </article>
        </section>
      </div>
    </section>
  </div>
</template>
