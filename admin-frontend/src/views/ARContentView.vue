<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import { ArrowDown, ArrowUp, Boxes, Download, Eye, LayoutGrid, List, Plus, QrCode, RotateCcw, Search, Video } from '@lucide/vue'
import { computed, ref, watch } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SkeletonTable from '@/components/SkeletonTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { useListState } from '@/composables/useListState'
import { api, query } from '@/lib/api'
import { formatDate, formatNumber } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import { useSessionStore } from '@/stores/session'
import type { ARContent, OptionsResponse, Paginated } from '@/types'

type SortKey = 'created_at' | 'views' | 'order_number'

const list = useListState({
  filters: { search: '', company_id: '', project_id: '', status: '', sort: '-created_at' },
  searchKeys: ['search'],
})
const session = useSessionStore()
const { filters, params, setFilter, setPage, setPageSize, reset } = list

const companies = useQuery({
  queryKey: ['company-options'],
  queryFn: () => api<OptionsResponse>('/api/admin-v2/options/companies'),
  staleTime: 300_000,
})
// One unscoped request keeps project names available for every row. Scoping the
// query to the selected company would leave every other row showing "Проект #id".
const projects = useQuery({
  queryKey: ['project-options', 'all'],
  queryFn: () => api<OptionsResponse>('/api/admin-v2/options/projects'),
  staleTime: 300_000,
})
const projectOptions = computed(() => (projects.data.value?.items || [])
  .filter((item) => !filters.company_id || String(item.company_id) === String(filters.company_id)))
const projectNames = computed(() => new Map(
  (projects.data.value?.items || []).map((item) => [Number(item.id), item.name]),
))
function projectName(id: number): string {
  return projectNames.value.get(id) || `Проект #${id}`
}
watch(() => filters.company_id, () => { if (filters.project_id) setFilter('project_id', '') })

const content = useQuery({
  queryKey: ['ar-content', params.value],
  queryFn: () => api<Paginated<ARContent>>(`/api/ar-content${query(params.value)}`),
  placeholderData: (previous) => previous,
})

const companyNames = computed(() => new Map((companies.data.value?.items || []).map((item) => [Number(item.id), item.name])))
function companyName(id: number): string {
  return companyNames.value.get(id) || `Компания #${id}`
}

const activeFilters = computed(() => {
  const output: Array<{ key: string; label: string }> = []
  if (filters.search) output.push({ key: 'search', label: `Поиск: ${filters.search}` })
  if (filters.company_id) output.push({ key: 'company_id', label: companyName(Number(filters.company_id)) })
  if (filters.project_id) {
    output.push({ key: 'project_id', label: projectName(Number(filters.project_id)) })
  }
  if (filters.status) output.push({ key: 'status', label: `Статус: ${filters.status}` })
  return output
})

function toggleSort(key: SortKey) {
  const current = filters.sort || '-created_at'
  setFilter('sort', current === `-${key}` ? key : `-${key}`)
}

function sortIcon(key: SortKey) {
  const current = filters.sort || '-created_at'
  return current === `-${key}` ? ArrowDown : current === key ? ArrowUp : null
}

const viewMode = ref<'table' | 'cards'>(
  localStorage.getItem('admin-v2-content-view') === 'cards' ? 'cards' : 'table',
)
function setViewMode(mode: 'table' | 'cards') {
  viewMode.value = mode
  localStorage.setItem('admin-v2-content-view', mode)
}

function expiry(item: ARContent): string {
  if (item.subscription_end) return formatDate(item.subscription_end)
  const created = new Date(item.created_at)
  if (Number.isNaN(created.getTime())) return '—'
  created.setFullYear(created.getFullYear() + (item.duration_years || 0))
  return formatDate(created.toISOString())
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Контент платформы"
      title="AR-контент"
      description="Заказы, портреты, видео, QR-коды и качество распознавания в одном месте."
    >
      <RouterLink v-if="session.hasPermission('content.manage')" class="button button-primary" to="/content/new"><Plus :size="17" /> Создать материал</RouterLink>
    </PageHeader>

    <div class="view-switch">
      <button type="button" :class="{ active: viewMode === 'table' }" @click="setViewMode('table')"><List :size="15" /> Таблица</button>
      <button type="button" :class="{ active: viewMode === 'cards' }" @click="setViewMode('cards')"><LayoutGrid :size="15" /> Карточки</button>
    </div>

    <div class="toolbar">
      <label class="search-field"><Search :size="18" /><input v-model="filters.search" placeholder="Заказ, клиент, UUID, проект, телефон или email" /></label>
      <select :value="filters.company_id" @change="setFilter('company_id', ($event.target as HTMLSelectElement).value)">
        <option value="">Все компании</option>
        <option v-for="company in companies.data.value?.items" :key="company.id" :value="company.id">{{ company.name }}</option>
      </select>
      <select :value="filters.project_id" :disabled="!filters.company_id" @change="setFilter('project_id', ($event.target as HTMLSelectElement).value)">
        <option value="">Все проекты</option>
        <option v-for="project in projectOptions" :key="project.id" :value="project.id">{{ project.name }}</option>
      </select>
      <select :value="filters.status" @change="setFilter('status', ($event.target as HTMLSelectElement).value)">
        <option value="">Все статусы</option>
        <option value="ready">Готово</option>
        <option value="active">Активно</option>
        <option value="pending">Ожидание</option>
        <option value="processing">Обработка</option>
        <option value="failed">Ошибка</option>
        <option value="low_quality">Низкое качество маркера</option>
        <option value="archived">Архив</option>
      </select>
    </div>

    <div v-if="activeFilters.length" class="filter-chips">
      <span v-for="item in activeFilters" :key="item.key" class="filter-chip">
        {{ item.label }}
        <button type="button" :aria-label="`Сбросить фильтр ${item.label}`" @click="setFilter(item.key, '')">×</button>
      </span>
      <button type="button" class="button button-ghost" @click="reset()"><RotateCcw :size="14" /> Сбросить всё</button>
    </div>

    <section class="card">
      <PageState v-if="content.isError.value" :error="content.error.value?.message" @retry="content.refetch()" />
      <PageState
        v-else-if="!content.isLoading.value && !content.data.value?.items.length"
        empty
        empty-title="AR-контент не найден"
        empty-text="Измените фильтры или создайте новый материал."
      >
        <RouterLink v-if="session.hasPermission('content.manage')" class="button button-primary" to="/content/new">Создать материал</RouterLink>
      </PageState>
      <template v-else-if="content.data.value">
        <div v-if="viewMode === 'table'" class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>
                  <button type="button" class="sort-button" @click="toggleSort('order_number')">
                    Заказ <component :is="sortIcon('order_number')" v-if="sortIcon('order_number')" :size="13" />
                  </button>
                </th>
                <th>Компания</th><th>Клиент</th><th>Статус</th>
                <th>История</th><th>Видео</th><th>Смена</th><th>Действует до</th>
                <th>
                  <button type="button" class="sort-button" @click="toggleSort('views')">
                    Просмотры <component :is="sortIcon('views')" v-if="sortIcon('views')" :size="13" />
                  </button>
                </th>
                <th>
                  <button type="button" class="sort-button" @click="toggleSort('created_at')">
                    Создан <component :is="sortIcon('created_at')" v-if="sortIcon('created_at')" :size="13" />
                  </button>
                </th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in content.data.value.items" :key="item.id">
                <td>
                  <div class="cell-main">
                    <span class="content-thumb">
                      <img v-if="item.thumbnail_url || item.photo_url" :src="item.thumbnail_url || item.photo_url || ''" alt="" @error="onPreviewError" />
                      <Boxes v-else :size="18" />
                    </span>
                    <span class="cell-copy">
                      <RouterLink :to="`/content/${item.id}`">{{ item.order_number }}</RouterLink>
                      <span>{{ projectName(item.project_id) }}</span>
                    </span>
                  </div>
                </td>
                <td>{{ companyName(item.company_id) }}</td>
                <td>
                  <span class="cell-copy">
                    <strong>{{ item.customer_name || 'Не указан' }}</strong>
                    <span>{{ item.customer_phone || item.customer_email || 'Нет контактов' }}</span>
                  </span>
                </td>
                <td><StatusBadge :status="item.marker_status === 'low_quality' ? 'low_quality' : item.status" /></td>
                <td>{{ item.active_video_title || '—' }}</td>
                <td><span class="inline-count"><Video :size="13" /> {{ item.videos_count ?? 0 }}</span></td>
                <td>{{ formatDate(item.rotation_next_change) }}</td>
                <td>{{ expiry(item) }}</td>
                <td class="numeric">{{ formatNumber(item.views_count) }}</td>
                <td>{{ formatDate(item.created_at) }}</td>
                <td>
                  <div class="row-actions">
                    <RouterLink class="icon-button" :to="`/content/${item.id}`" aria-label="Открыть"><Eye :size="16" /></RouterLink>
                    <a class="icon-button" :href="`/api/ar-content/${item.id}/qr-code.svg`" :aria-label="`QR ${item.order_number}`" download><QrCode :size="16" /></a>
                    <a v-if="item.qr_code_url" class="icon-button" :href="item.qr_code_url" :aria-label="`PNG ${item.order_number}`" download><Download :size="16" /></a>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>

        <div v-else class="content-cards">
          <article v-for="item in content.data.value.items" :key="item.id" class="content-card">
            <RouterLink class="content-card-media" :to="`/content/${item.id}`">
              <img v-if="item.thumbnail_url || item.photo_url" :src="item.thumbnail_url || item.photo_url || ''" alt="" @error="onPreviewError" />
              <Boxes v-else :size="34" />
              <span class="content-card-status"><StatusBadge :status="item.marker_status === 'low_quality' ? 'low_quality' : item.status" /></span>
            </RouterLink>
            <div class="content-card-body">
              <div class="content-card-title">
                <RouterLink :to="`/content/${item.id}`">{{ item.order_number }}</RouterLink>
                <span>{{ companyName(item.company_id) }} · {{ projectName(item.project_id) }}</span>
              </div>
              <div class="content-card-facts">
                <span><strong>{{ item.customer_name || 'Клиент не указан' }}</strong></span>
                <span><Video :size="13" /> {{ item.videos_count ?? 0 }} видео · {{ item.active_video_title || 'активная история не выбрана' }}</span>
                <span>Смена: {{ formatDate(item.rotation_next_change) }} · до {{ expiry(item) }}</span>
                <span>{{ formatNumber(item.views_count) }} просмотров</span>
              </div>
              <div class="content-card-actions">
                <RouterLink class="button button-secondary" :to="`/content/${item.id}`"><Eye :size="14" /> Открыть</RouterLink>
                <a class="button button-secondary" :href="`/api/ar-content/${item.id}/qr-code.svg`" download><QrCode :size="14" /> QR SVG</a>
                <a v-if="item.qr_code_url" class="button button-ghost" :href="item.qr_code_url" download><Download :size="14" /> PNG</a>
              </div>
            </div>
          </article>
        </div>

        <PaginationBar
          :page="content.data.value.page"
          :total-pages="content.data.value.total_pages"
          :total="content.data.value.total"
          :page-size="content.data.value.page_size"
          unit="материалов"
          @change="setPage"
          @page-size="setPageSize"
        />
      </template>
      <SkeletonTable v-if="content.isLoading.value" :rows="8" :columns="11" />
    </section>
  </div>
</template>
