<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import {
  Boxes, Building2, Clock3, DatabaseBackup, Eye, FolderKanban, Plus,
  RefreshCw, ShieldCheck, TriangleAlert,
} from '@lucide/vue'
import { computed } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import SkeletonTable from '@/components/SkeletonTable.vue'
import StatCard from '@/components/StatCard.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import TrendChart from '@/components/TrendChart.vue'
import { api } from '@/lib/api'
import { formatBytes, formatDate, formatNumber } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import { useSessionStore } from '@/stores/session'
import type { DashboardData } from '@/types'

const session = useSessionStore()
const dashboard = useQuery({
  queryKey: ['dashboard'],
  queryFn: () => api<DashboardData>('/api/admin-v2/dashboard'),
  refetchInterval: 60_000,
  staleTime: 30_000,
})

const data = computed(() => dashboard.data.value)
const trend = computed(() => data.value?.views.trend || [])
const weeklyGrowth = computed(() => {
  const points = trend.value
  if (points.length < 14) return null
  const previous = points.slice(0, 7).reduce((sum, item) => sum + item.views, 0)
  const current = points.slice(7).reduce((sum, item) => sum + item.views, 0)
  if (!previous) return null
  return Math.round(((current - previous) / previous) * 100)
})
const backupTone = computed(() => {
  const status = data.value?.backup?.status
  if (status === 'completed' || status === 'ok') return 'ok'
  if (status === 'failed' || status === 'running') return 'error'
  return 'neutral'
})
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Оперативная картина"
      title="Панель управления"
      description="Состояние платформы, активность контента и задачи, требующие внимания."
    >
      <button class="button button-secondary" :disabled="dashboard.isFetching.value" @click="dashboard.refetch()">
        <RefreshCw :size="16" :class="{ spin: dashboard.isFetching.value }" /> Обновить
      </button>
      <RouterLink v-if="session.hasPermission('content.manage')" class="button button-primary" to="/content/new"><Plus :size="17" /> Новый AR-контент</RouterLink>
    </PageHeader>

    <PageState
      v-if="dashboard.isError.value"
      :error="dashboard.error.value?.message"
      @retry="dashboard.refetch()"
    />

    <template v-else-if="dashboard.isLoading.value">
      <section class="stat-grid">
        <div v-for="index in 4" :key="index" class="card stat-card">
          <div class="skeleton skeleton-row short" />
          <div class="skeleton skeleton-row" style="height:28px;margin-top:24px;width:70%" />
        </div>
      </section>
      <section class="card dashboard-table">
        <div class="card-header"><h2>Загрузка сводки</h2></div>
        <SkeletonTable :rows="6" :columns="5" />
      </section>
    </template>

    <template v-else-if="data">
      <section class="stat-grid">
        <StatCard
          label="Компаний"
          :value="data.companies.total"
          :detail="`${data.companies.active} активных`"
          :icon="Building2"
        />
        <StatCard
          label="Проектов"
          :value="data.projects.total"
          :detail="`${data.projects.active} активных`"
          :icon="FolderKanban"
        />
        <StatCard
          label="AR-материалов"
          :value="data.content.total"
          :detail="`${data.content.ready} готово`"
          :icon="Boxes"
          :tone="data.content.failed ? 'danger' : 'primary'"
        />
        <StatCard
          label="Просмотров за 30 дней"
          :value="data.views.last_30_days"
          :detail="weeklyGrowth === null ? `${formatNumber(data.views.last_7_days)} за 7 дней` : `${weeklyGrowth > 0 ? '+' : ''}${weeklyGrowth}% к прошлой неделе`"
          :icon="Eye"
          :spark="trend"
          :tone="weeklyGrowth !== null && weeklyGrowth < 0 ? 'warning' : 'positive'"
        />
      </section>

      <section class="attention-grid" aria-label="Требуют внимания">
        <RouterLink class="attention-card" :class="{ clear: !data.content.failed }" to="/content?status=failed">
          <TriangleAlert :size="21" />
          <div><strong>{{ data.content.failed }}</strong><span>ошибок обработки</span></div>
        </RouterLink>
        <RouterLink class="attention-card warning" :class="{ clear: !data.content.low_quality }" to="/content">
          <TriangleAlert :size="21" />
          <div><strong>{{ data.content.low_quality }}</strong><span>маркеров низкого качества</span></div>
        </RouterLink>
        <div class="attention-card neutral">
          <Clock3 :size="21" />
          <div><strong>{{ formatNumber(data.views.unique_sessions_30d) }}</strong><span>уникальных сессий за 30 дней</span></div>
        </div>
      </section>

      <section v-if="session.isSuperAdmin" class="health-strip">
        <RouterLink class="health-item" :class="backupTone === 'error' ? 'error' : ''" to="/backups">
          <DatabaseBackup :size="18" />
          <div>
            <strong>{{ data.backup ? `Копия #${data.backup.id} · ${data.backup.status}` : 'Резервных копий нет' }}</strong>
            <span>{{ data.backup ? formatDate(data.backup.started_at) : 'Запустите первую копию' }}</span>
          </div>
        </RouterLink>
        <div class="health-item" :class="data.backup?.verification_status === 'ok' ? '' : 'warning'">
          <ShieldCheck :size="18" />
          <div>
            <strong>{{ data.backup?.verification_status || 'Проверка не выполнялась' }}</strong>
            <span>последняя проверка целостности</span>
          </div>
        </div>
        <div class="health-item">
          <DatabaseBackup :size="18" />
          <div>
            <strong>{{ data.backup?.size_bytes ? formatBytes(data.backup.size_bytes) : '—' }}</strong>
            <span>размер последнего дампа</span>
          </div>
        </div>
      </section>

      <section class="card dashboard-table">
        <div class="card-header">
          <div><h2>Динамика просмотров</h2><p>AR-сессии за последние 14 дней · обновляется раз в минуту</p></div>
          <div class="trend-legend"><i /> <span>Просмотры</span></div>
        </div>
        <div class="card-body"><TrendChart :points="trend" /></div>
      </section>

      <section class="card dashboard-table">
        <div class="card-header">
          <div><h2>Последний AR-контент</h2><p>Недавно созданные материалы во всех доступных компаниях</p></div>
          <RouterLink class="button button-ghost" to="/content">Открыть все</RouterLink>
        </div>
        <PageState v-if="!data.recent_content.length" empty empty-title="AR-контента ещё нет">
          <RouterLink v-if="session.hasPermission('content.manage')" class="button button-primary" to="/content/new">Создать первый материал</RouterLink>
        </PageState>
        <div v-else class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Материал</th><th>Компания / проект</th><th>Статус</th><th>Просмотры</th><th>Создан</th></tr></thead>
            <tbody>
              <tr v-for="item in data.recent_content" :key="item.id">
                <td>
                  <div class="cell-main">
                    <span class="content-thumb">
                      <img v-if="item.thumbnail_url || item.photo_url" :src="item.thumbnail_url || item.photo_url || ''" alt="" @error="onPreviewError" />
                      <Boxes v-else :size="18" />
                    </span>
                    <span class="cell-copy">
                      <RouterLink :to="`/content/${item.id}`">{{ item.order_number }}</RouterLink>
                      <span>{{ item.customer_name || 'Заказчик не указан' }}</span>
                    </span>
                  </div>
                </td>
                <td><span class="cell-copy"><strong>{{ item.company_name }}</strong><span>{{ item.project_name }}</span></span></td>
                <td><StatusBadge :status="item.marker_status === 'low_quality' ? 'low_quality' : item.status" /></td>
                <td class="numeric">{{ formatNumber(item.views_count) }}</td>
                <td>{{ formatDate(item.created_at) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>
