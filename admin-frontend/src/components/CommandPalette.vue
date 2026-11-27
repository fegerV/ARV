<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import {
  Activity, Bell, Boxes, Building2, ChartNoAxesCombined, CornerDownLeft, DatabaseBackup,
  CalendarDays, FileClock, Film, FolderKanban, Search, Settings, X,
} from '@lucide/vue'
import type { Component } from 'vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { closeCommand, commandState } from '@/composables/useCommandPalette'
import { api } from '@/lib/api'
import { useSessionStore } from '@/stores/session'
import type { SearchResults } from '@/types'

interface CommandItem {
  key: string
  group: string
  label: string
  sub: string
  icon: Component
  path: string
  query?: Record<string, string>
}

const router = useRouter()
const session = useSessionStore()
const text = ref('')
const debounced = ref('')
const selected = ref(0)
const input = ref<HTMLInputElement | null>(null)
let timer: number | undefined

watch(text, (value) => {
  window.clearTimeout(timer)
  timer = window.setTimeout(() => {
    debounced.value = value.trim()
    selected.value = 0
  }, 180)
})

watch(() => commandState.open, (open) => {
  if (!open) return
  text.value = ''
  debounced.value = ''
  selected.value = 0
  void nextTick(() => input.value?.focus())
})

const navigation: CommandItem[] = [
  { key: 'nav-dashboard', group: 'Разделы', label: 'Обзор', sub: 'Панель управления', icon: Activity, path: '/' },
  { key: 'nav-companies', group: 'Разделы', label: 'Компании', sub: 'Клиенты платформы', icon: Building2, path: '/companies' },
  { key: 'nav-projects', group: 'Разделы', label: 'Проекты', sub: 'Структура контента', icon: FolderKanban, path: '/projects' },
  { key: 'nav-content', group: 'Разделы', label: 'AR-контент', sub: 'Заказы и материалы', icon: Boxes, path: '/content' },
  { key: 'nav-videos', group: 'Разделы', label: 'Видеотека', sub: 'Файлы и расписания', icon: Film, path: '/videos' },
  { key: 'nav-calendar', group: 'Разделы', label: 'Календарь', sub: 'Запланированные истории', icon: CalendarDays, path: '/calendar' },
  { key: 'nav-analytics', group: 'Разделы', label: 'Аналитика', sub: 'Просмотры и вовлечённость', icon: ChartNoAxesCombined, path: '/analytics' },
  { key: 'nav-notifications', group: 'Разделы', label: 'Уведомления', sub: 'События платформы', icon: Bell, path: '/notifications' },
  { key: 'nav-storage', group: 'Разделы', label: 'Хранилище', sub: 'Подключения и доступность', icon: DatabaseBackup, path: '/storage' },
  { key: 'nav-backups', group: 'Разделы', label: 'Резервные копии', sub: 'История и восстановление', icon: FileClock, path: '/backups' },
  { key: 'nav-logs', group: 'Разделы', label: 'Журнал системы', sub: 'Диагностика', icon: Activity, path: '/logs' },
  { key: 'nav-settings', group: 'Разделы', label: 'Настройки', sub: 'Конфигурация платформы', icon: Settings, path: '/settings' },
]

const restricted = new Set(['/backups', '/logs', '/settings'])
const visibleNavigation = computed(() => navigation.filter((item) => session.isSuperAdmin || !restricted.has(item.path)))

const results = useQuery({
  queryKey: computed(() => ['command-search', debounced.value]),
  queryFn: () => api<SearchResults>(`/api/admin-v2/search?q=${encodeURIComponent(debounced.value)}`),
  enabled: computed(() => commandState.open && debounced.value.length >= 2),
  staleTime: 15_000,
})

const items = computed<CommandItem[]>(() => {
  const base = visibleNavigation.value.filter((item) => !debounced.value || item.label.toLowerCase().includes(debounced.value.toLowerCase()))
  const found = results.data.value
  if (!found) return base
  return [
    ...base,
    ...found.companies.map((item) => ({
      key: `company-${item.id}`, group: 'Компании', label: item.name, sub: 'Открыть AR-контент компании',
      icon: Building2, path: '/content', query: { company_id: String(item.id) },
    })),
    ...found.projects.map((item) => ({
      key: `project-${item.id}`, group: 'Проекты', label: item.name, sub: 'Открыть AR-контент проекта',
      icon: FolderKanban, path: '/content', query: { company_id: String(item.company_id), project_id: String(item.id) },
    })),
    ...found.content.map((item) => ({
      key: `content-${item.id}`, group: 'AR-контент', label: item.order_number,
      sub: [item.customer_name, item.customer_phone].filter(Boolean).join(' · ') || 'Материал',
      icon: Boxes, path: `/content/${item.id}`,
    })),
  ]
})

const groups = computed(() => {
  const output: Array<{ name: string; items: CommandItem[] }> = []
  for (const item of items.value) {
    const group = output.find((entry) => entry.name === item.group)
    if (group) group.items.push(item)
    else output.push({ name: item.group, items: [item] })
  }
  return output
})

function navigate(item: CommandItem) {
  closeCommand()
  void router.push({ path: item.path, query: item.query })
}

function onGlobalKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    commandState.open = !commandState.open
    return
  }
  if (!commandState.open) return
  if (event.key === 'Escape') {
    event.preventDefault()
    closeCommand()
  } else if (event.key === 'ArrowDown') {
    event.preventDefault()
    selected.value = items.value.length ? (selected.value + 1) % items.value.length : 0
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    selected.value = items.value.length ? (selected.value - 1 + items.value.length) % items.value.length : 0
  } else if (event.key === 'Enter' && items.value[selected.value]) {
    event.preventDefault()
    navigate(items.value[selected.value])
  }
}

onMounted(() => window.addEventListener('keydown', onGlobalKeydown))
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown)
  window.clearTimeout(timer)
})
</script>

<template>
  <Teleport to="body">
    <div v-if="commandState.open" class="command-backdrop" @mousedown.self="closeCommand()">
      <div class="command" role="dialog" aria-modal="true" aria-label="Глобальный поиск">
        <div class="command-input">
          <Search :size="19" />
          <input ref="input" v-model="text" placeholder="Найти компанию, проект, заказ или раздел…" aria-label="Поиск" />
          <button type="button" class="icon-button" aria-label="Закрыть" @click="closeCommand()"><X :size="17" /></button>
        </div>
        <div class="command-results">
          <template v-if="groups.length">
            <template v-for="group in groups" :key="group.name">
              <div class="command-group">{{ group.name }}</div>
              <button
                v-for="item in group.items"
                :key="item.key"
                type="button"
                class="command-item"
                :class="{ selected: items[selected]?.key === item.key }"
                @mouseenter="selected = items.indexOf(item)"
                @click="navigate(item)"
              >
                <component :is="item.icon" :size="17" />
                <span><strong>{{ item.label }}</strong><small>{{ item.sub }}</small></span>
              </button>
            </template>
          </template>
          <div v-else-if="results.isFetching.value" class="command-empty">Ищем…</div>
          <div v-else class="command-empty">Ничего не найдено. Попробуйте номер заказа или имя клиента.</div>
        </div>
        <div class="command-footer"><span>↑ ↓ — выбрать</span><span><CornerDownLeft :size="11" /> — открыть · Esc — закрыть</span></div>
      </div>
    </div>
  </Teleport>
</template>
