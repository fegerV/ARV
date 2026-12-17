<script setup lang="ts">
import { useQuery } from '@tanstack/vue-query'
import {
  Activity, Bell, Boxes, Building2, ChartNoAxesCombined, ChevronDown, DatabaseBackup,
  CalendarDays, FileClock, Film, FolderKanban, HelpCircle, LogOut, Menu, Moon, Search, Settings, Sun, X,
} from '@lucide/vue'
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'

import { openCommand } from '@/composables/useCommandPalette'
import { api } from '@/lib/api'
import { initials } from '@/lib/format'
import { useSessionStore } from '@/stores/session'
import type { NotificationItem, Paginated } from '@/types'

const session = useSessionStore()
const route = useRoute()
const userMenu = ref(false)
const userMenuWrap = ref<HTMLElement | null>(null)
const online = ref(navigator.onLine)
const updateConnectivity = () => { online.value = navigator.onLine }

// The menu is a popover, so it must close the way every other popover does:
// a click outside it, Escape, or a route change.
function onDocumentPointerDown(event: MouseEvent) {
  if (!userMenu.value) return
  if (!userMenuWrap.value?.contains(event.target as Node)) userMenu.value = false
}
function onDocumentKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && userMenu.value) userMenu.value = false
}
watch(() => route.fullPath, () => { userMenu.value = false })

// The sidebar scrolls on short windows; the current page must never be the
// half-clipped item at the bottom edge. Runs on mount too, because the first
// render is not a route change.
watch(() => route.path, async () => {
  await nextTick()
  document.querySelector('.sidebar-nav .nav-link.active')?.scrollIntoView({ block: 'nearest' })
}, { immediate: true })

onMounted(() => {
  window.addEventListener('online', updateConnectivity)
  window.addEventListener('offline', updateConnectivity)
  document.addEventListener('mousedown', onDocumentPointerDown)
  window.addEventListener('keydown', onDocumentKeydown)
})
onBeforeUnmount(() => {
  window.removeEventListener('online', updateConnectivity)
  window.removeEventListener('offline', updateConnectivity)
  document.removeEventListener('mousedown', onDocumentPointerDown)
  window.removeEventListener('keydown', onDocumentKeydown)
})

const primary = [
  { to: '/', label: 'Обзор', icon: Activity },
  { to: '/companies', label: 'Компании', icon: Building2 },
  { to: '/projects', label: 'Проекты', icon: FolderKanban },
  { to: '/content', label: 'AR-контент', icon: Boxes },
  { to: '/videos', label: 'Видеотека', icon: Film },
  { to: '/calendar', label: 'Календарь', icon: CalendarDays },
  { to: '/analytics', label: 'Аналитика', icon: ChartNoAxesCombined },
  { to: '/notifications', label: 'Уведомления', icon: Bell },
]

const system = computed(() => [
  { to: '/storage', label: 'Хранилище', icon: DatabaseBackup, show: session.hasModule('storage') },
  { to: '/backups', label: 'Резервные копии', icon: FileClock, show: session.hasModule('backups') },
  { to: '/logs', label: 'Журнал системы', icon: Activity, show: session.hasModule('logs') },
  { to: '/settings', label: 'Настройки', icon: Settings, show: session.hasModule('settings') },
].filter((item) => item.show))

const notifications = useQuery({
  queryKey: ['notifications'],
  queryFn: () => api<Paginated<NotificationItem>>('/api/notifications?limit=100'),
  staleTime: 60_000,
})
const unread = computed(() => (notifications.data.value?.items || []).filter((item) => !item.is_read).length)

function isActive(path: string): boolean {
  return path === '/' ? route.path === '/' : route.path.startsWith(path)
}
</script>

<template>
  <div class="app-shell">
    <div v-if="session.sidebarOpen" class="sidebar-overlay" @click="session.sidebarOpen = false" />
    <aside class="sidebar" :class="{ open: session.sidebarOpen }">
      <div class="brand">
        <div class="brand-mark"><span>V</span></div>
        <div><strong>{{ session.site?.title || 'V-Portal' }}</strong><span>Admin console</span></div>
        <button class="icon-button sidebar-close" aria-label="Закрыть меню" @click="session.sidebarOpen = false"><X :size="20" /></button>
      </div>

      <nav class="sidebar-nav" aria-label="Основная навигация">
        <p class="nav-section">Рабочее пространство</p>
        <RouterLink
          v-for="item in primary"
          :key="item.to"
          :to="item.to"
          class="nav-link"
          :class="{ active: isActive(item.to) }"
          @click="session.sidebarOpen = false"
        >
          <component :is="item.icon" :size="19" /><span>{{ item.label }}</span>
        </RouterLink>
        <p class="nav-section">Система</p>
        <RouterLink
          v-for="item in system"
          :key="item.to"
          :to="item.to"
          class="nav-link"
          :class="{ active: isActive(item.to) }"
          @click="session.sidebarOpen = false"
        >
          <component :is="item.icon" :size="19" /><span>{{ item.label }}</span>
        </RouterLink>
      </nav>

      <a class="support-card" href="/help">
        <HelpCircle :size="20" />
        <div><strong>Нужна помощь?</strong><span>Открыть руководство</span></div>
      </a>
    </aside>

    <div class="main-column">
      <div v-if="!online" class="offline-banner" role="status">Нет подключения к сети. Изменения временно недоступны.</div>
      <header class="topbar">
        <button class="icon-button mobile-menu" aria-label="Открыть меню" @click="session.sidebarOpen = true"><Menu :size="21" /></button>
        <button type="button" class="global-search" @click="openCommand()">
          <Search :size="18" /><span>Найти компанию, проект, заказ…</span><kbd>⌘ K</kbd>
        </button>
        <div class="topbar-actions">
          <button class="icon-button" :aria-label="session.dark ? 'Светлая тема' : 'Тёмная тема'" @click="session.toggleTheme()">
            <Sun v-if="session.dark" :size="19" /><Moon v-else :size="19" />
          </button>
          <RouterLink class="icon-button notification-link" to="/notifications" aria-label="Уведомления">
            <Bell :size="19" /><span v-if="unread" class="notification-dot">{{ unread > 9 ? '9+' : unread }}</span>
          </RouterLink>
          <div ref="userMenuWrap" class="user-menu-wrap">
            <button
              class="user-button"
              type="button"
              aria-haspopup="menu"
              :aria-expanded="userMenu"
              @click="userMenu = !userMenu"
            >
              <span class="avatar">{{ initials(session.user?.full_name) }}</span>
              <span class="user-copy"><strong>{{ session.user?.full_name }}</strong><small>{{ session.isSuperAdmin ? 'Суперадминистратор' : session.user?.role }}</small></span>
              <ChevronDown :size="16" />
            </button>
            <div v-if="userMenu" class="user-menu" role="menu">
              <div><strong>{{ session.user?.full_name }}</strong><span>{{ session.user?.email }}</span></div>
              <a href="/admin" target="_blank" role="menuitem"><Activity :size="17" /> Старая админка</a>
              <button type="button" role="menuitem" @click="session.logout()"><LogOut :size="17" /> Выйти</button>
            </div>
          </div>
        </div>
      </header>

      <main class="content-area">
        <RouterView v-slot="{ Component }">
          <Transition name="page" mode="out-in"><component :is="Component" /></Transition>
        </RouterView>
      </main>
    </div>
  </div>
</template>
