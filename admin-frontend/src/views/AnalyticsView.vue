<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import {
  Clock3, Download, Eye, Film, Globe2, MonitorSmartphone, RefreshCw,
  Smartphone, Users,
} from '@lucide/vue'
import { computed, ref } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import StatCard from '@/components/StatCard.vue'
import TrendChart from '@/components/TrendChart.vue'
import { api, query } from '@/lib/api'
import { formatNumber } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import type { AnalyticsData } from '@/types'
import { useSessionStore } from '@/stores/session'

const session = useSessionStore()

const days = ref(30)
const analytics = useQuery({
  queryKey: computed(() => ['analytics', days.value]),
  queryFn: () => api<AnalyticsData>(`/api/admin-v2/analytics${query({ days: days.value })}`),
  staleTime: 60_000,
})

interface DeviceCompatibility {
  days: number
  events_total: number
  installations_total: number
  checked_installations: number
  supported_installations: number
  supported_percent: number
  support_denominator: number
  unknown_installations: number
  by_state: Record<string, number>
  top_models: Array<{ model: string; installations: number }>
  android_versions: Array<{ version: string; installations: number }>
  app_versions: Array<{ version: string; installations: number }>
  session_results: Record<string, number>
}

const deviceCompatibility = useQuery({
  enabled: computed(() => session.isSuperAdmin),
  queryKey: computed(() => ['device-compatibility', days.value]),
  queryFn: () => api<DeviceCompatibility>(`/api/admin-v2/analytics/device-compatibility${query({ days: days.value })}`),
  staleTime: 60_000,
  retry: false,
})
const devices = computed(() => deviceCompatibility.data.value)

const data = computed(() => analytics.data.value)
const totalViews = computed(() => data.value?.summary.views || 0)
const labels: Record<string, string> = {
  desktop: 'Десктоп',
  mobile: 'Мобильные',
  android: 'Android',
  ios: 'iOS',
  unknown: 'Неизвестно',
}

function label(value: string): string {
  return labels[value.toLowerCase()] || value
}

function share(value: number): number {
  return totalViews.value ? Math.round((value / totalViews.value) * 100) : 0
}

function exportCsv() {
  if (!data.value) return
  const rows = [
    'date;views',
    ...data.value.daily.map((point) => `${point.day};${point.views}`),
  ].join('\n')
  const url = URL.createObjectURL(new Blob([`\uFEFF${rows}`], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `analytics-${days.value}d.csv`
  link.click()
  URL.revokeObjectURL(url)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Поведение аудитории"
      title="Аналитика"
      description="Просмотры, уникальные сессии, вовлечённость и распределение аудитории."
    >
      <select v-model="days" class="field period-select" aria-label="Период">
        <option :value="7">7 дней</option>
        <option :value="30">30 дней</option>
        <option :value="90">90 дней</option>
        <option :value="365">Год</option>
      </select>
      <button class="button button-secondary" :disabled="!data" @click="exportCsv">
        <Download :size="16" /> Экспорт CSV
      </button>
      <button class="button button-secondary" :disabled="analytics.isFetching.value" @click="analytics.refetch()">
        <RefreshCw :size="16" :class="{ spin: analytics.isFetching.value }" /> Обновить
      </button>
    </PageHeader>

    <PageState
      v-if="analytics.isLoading.value || analytics.isError.value"
      :loading="analytics.isLoading.value"
      :error="analytics.error.value?.message"
      @retry="analytics.refetch()"
    />

    <template v-else-if="data">
      <section class="stat-grid">
        <StatCard label="Просмотров" :value="data.summary.views" :icon="Eye" />
        <StatCard label="Уникальных сессий" :value="data.summary.unique_sessions" :icon="Users" />
        <StatCard label="Средняя длительность" :value="`${data.summary.avg_duration} сек`" :icon="Clock3" />
        <StatCard label="Запусков видео" :value="`${data.summary.video_rate}%`" :icon="Film" />
      </section>

      <div class="analytics-meta">
        <span>Период: {{ days }} дн.</span>
        <span v-if="data.generated_at">Обновлено: {{ new Date(data.generated_at).toLocaleString('ru-RU') }}</span>
      </div>

      <div class="analytics-grid">
        <section class="card chart-card">
          <div class="card-header">
            <div><h2>Динамика просмотров</h2><p>Количество AR-сессий по дням</p></div>
            <div class="trend-legend"><i />Просмотры</div>
          </div>
          <div class="card-body"><TrendChart :points="data.daily" /></div>
        </section>

        <section class="card">
          <div class="card-header"><div><h2>Устройства</h2><p>Распределение по типам</p></div></div>
          <div class="card-body device-list">
            <div v-for="device in data.devices" :key="device.name">
              <span>{{ label(device.name) }}</span>
              <strong>{{ formatNumber(device.value) }} · {{ share(device.value) }}%</strong>
              <div class="meter"><span :style="{ width: `${share(device.value)}%` }" /></div>
            </div>
            <PageState v-if="!data.devices.length" empty empty-title="Нет данных об устройствах" />
          </div>
        </section>
      </div>

      <div class="analytics-secondary-grid">
        <section class="card">
          <div class="card-header"><div><h2>Браузеры</h2><p>Открытия AR-сценария</p></div><Globe2 :size="17" /></div>
          <div class="card-body device-list">
            <div v-for="browser in data.browsers" :key="browser.name">
              <span>{{ label(browser.name) }}</span>
              <strong>{{ formatNumber(browser.value) }} · {{ share(browser.value) }}%</strong>
              <div class="meter"><span :style="{ width: `${share(browser.value)}%` }" /></div>
            </div>
            <PageState v-if="!data.browsers.length" empty empty-title="Нет данных о браузерах" />
          </div>
        </section>

        <section class="card">
          <div class="card-header">
            <div><h2>Модели устройств</h2><p>Топ мобильных устройств</p></div>
            <MonitorSmartphone :size="17" />
          </div>
          <div class="card-body device-list">
            <div v-for="model in data.device_models" :key="model.name">
              <span><Smartphone :size="13" /> {{ model.name }}</span>
              <strong>{{ formatNumber(model.value) }} · {{ share(model.value) }}%</strong>
              <div class="meter"><span :style="{ width: `${share(model.value)}%` }" /></div>
            </div>
            <PageState v-if="!data.device_models.length" empty empty-title="Модели не передаются" />
          </div>
        </section>
      </div>

      <section class="card">
        <div class="card-header"><div><h2>Компании</h2><p>Активность и вовлечённость по арендаторам</p></div></div>
        <PageState v-if="!data.companies.length" empty empty-title="Нет активности компаний" />
        <div v-else class="table-wrap">
          <table class="data-table company-table">
            <thead><tr><th>Компания</th><th>Просмотры</th><th>Сессии</th><th>Среднее время</th><th>Запуск видео</th></tr></thead>
            <tbody>
              <tr v-for="company in data.companies" :key="company.id">
                <td><strong>{{ company.name }}</strong></td>
                <td>{{ formatNumber(company.views) }}</td>
                <td>{{ formatNumber(company.sessions) }}</td>
                <td>{{ company.avg_duration }} сек</td>
                <td>
                  <div class="company-rate"><span>{{ company.video_rate }}%</span><div class="meter"><span :style="{ width: `${company.video_rate}%` }" /></div></div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="card top-content">
        <div class="card-header"><div><h2>Популярный контент</h2><p>Лидеры по просмотрам за выбранный период</p></div></div>
        <PageState v-if="!data.top_content.length" empty empty-title="Рейтинг пока не сформирован" />
        <div v-else class="top-content-grid">
          <RouterLink v-for="(item, index) in data.top_content" :key="item.id" :to="`/content/${item.id}`">
            <span class="content-rank">{{ index + 1 }}</span>
            <span class="content-thumb"><img v-if="item.thumbnail_url || item.photo_url" :src="item.thumbnail_url || item.photo_url || ''" alt="" @error="onPreviewError" /></span>
            <span class="content-copy">
              <strong>{{ item.order_number }}</strong>
              <small>{{ item.company_name || `Компания #${item.company_id}` }}</small>
            </span>
            <span class="content-views">{{ formatNumber(item.views) }}</span>
          </RouterLink>
        </div>
      </section>
    </template>

    <section v-if="session.isSuperAdmin" class="card device-compat">
      <div class="card-header">
        <div>
          <h2><Smartphone :size="18" /> Совместимость устройств</h2>
          <p>Последняя проверка каждой установки за выбранный период. Доступно суперадминистратору.</p>
        </div>
      </div>
      <PageState
        v-if="deviceCompatibility.isLoading.value || deviceCompatibility.isError.value"
        :loading="deviceCompatibility.isLoading.value"
        :error="deviceCompatibility.error.value?.message"
        @retry="deviceCompatibility.refetch()"
      />
      <template v-else-if="devices">
        <p class="muted">Доля поддержки рассчитана среди {{ devices.support_denominator }} установок с известным результатом. Не определено: {{ devices.unknown_installations }}.</p>
        <div class="stat-grid">
          <StatCard label="Проверено установок" :value="formatNumber(devices.checked_installations)" :icon="Smartphone" />
          <StatCard label="С поддержкой ARCore" :value="`${devices.supported_percent}%`" :icon="Users" />
          <StatCard label="Всего событий" :value="formatNumber(devices.events_total)" :icon="Clock3" />
          <StatCard label="Установок" :value="formatNumber(devices.installations_total)" :icon="Globe2" />
        </div>
        <div class="compat-states">
          <div v-for="(count, state) in devices.by_state" :key="state" class="compat-state">
            <span>{{ state.replaceAll('_', ' ').toLowerCase() }}</span>
            <strong>{{ formatNumber(count) }}</strong>
          </div>
        </div>
        <div class="compat-lists">
          <div>
            <h3>Популярные модели</h3>
            <p v-for="item in devices.top_models" :key="item.model">{{ item.model }} — {{ formatNumber(item.installations) }}</p>
            <p v-if="!devices.top_models.length" class="muted">Нет данных</p>
          </div>
          <div>
            <h3>Версии Android</h3>
            <p v-for="item in devices.android_versions" :key="item.version">{{ item.version }} — {{ formatNumber(item.installations) }}</p>
            <p v-if="!devices.android_versions.length" class="muted">Нет данных</p>
          </div>
          <div>
            <h3>Версии приложения</h3>
            <p v-for="item in devices.app_versions" :key="item.version">{{ item.version }} — {{ formatNumber(item.installations) }}</p>
            <p v-if="!devices.app_versions.length" class="muted">Нет данных</p>
          </div>
        </div>
      </template>
    </section>
  </div>
</template>
