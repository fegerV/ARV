import { createRouter, createWebHistory } from 'vue-router'

import { useSessionStore } from '@/stores/session'

const router = createRouter({
  history: createWebHistory('/admin-v2/'),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    { path: '/', name: 'dashboard', component: () => import('@/views/DashboardView.vue'), meta: { module: 'dashboard' } },
    { path: '/companies', name: 'companies', component: () => import('@/views/CompaniesView.vue'), meta: { module: 'companies' } },
    { path: '/projects', name: 'projects', component: () => import('@/views/ProjectsView.vue'), meta: { module: 'projects' } },
    { path: '/content', name: 'content', component: () => import('@/views/ARContentView.vue'), meta: { module: 'content' } },
    { path: '/content/new', name: 'content-new', component: () => import('@/views/ARContentFormView.vue'), meta: { module: 'content', permission: 'content.manage' } },
    { path: '/content/:id', name: 'content-detail', component: () => import('@/views/ARContentDetailView.vue'), meta: { module: 'content' } },
    { path: '/content/:id/edit', name: 'content-edit', component: () => import('@/views/ARContentFormView.vue'), meta: { module: 'content', permission: 'content.manage' } },
    { path: '/videos', name: 'videos', component: () => import('@/views/VideosView.vue'), meta: { module: 'videos' } },
    { path: '/calendar', name: 'calendar', component: () => import('@/views/CalendarView.vue'), meta: { module: 'calendar' } },
    { path: '/analytics', name: 'analytics', component: () => import('@/views/AnalyticsView.vue'), meta: { module: 'analytics' } },
    { path: '/notifications', name: 'notifications', component: () => import('@/views/NotificationsView.vue'), meta: { module: 'notifications' } },
    { path: '/storage', name: 'storage', component: () => import('@/views/StorageView.vue'), meta: { module: 'storage' } },
    { path: '/backups', name: 'backups', component: () => import('@/views/BackupsView.vue'), meta: { module: 'backups', superAdmin: true } },
    { path: '/logs', name: 'logs', component: () => import('@/views/LogsView.vue'), meta: { module: 'logs', superAdmin: true } },
    { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue'), meta: { module: 'settings', superAdmin: true } },
    { path: '/unavailable', name: 'startup-error', component: () => import('@/views/StartupErrorView.vue') },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('@/views/NotFoundView.vue') },
  ],
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  if (to.name === 'startup-error') return true
  if (!session.loaded) {
    try {
      await session.load()
    } catch (error) {
      if (typeof error === 'object' && error && 'status' in error && (error as { status: number }).status === 401) {
        const next = encodeURIComponent(`/admin-v2${to.fullPath === '/' ? '' : to.fullPath}`)
        window.location.assign(`/admin/login?next=${next}`)
        return false
      }
      return { name: 'startup-error' }
    }
  }
  if (to.meta.module && !session.hasModule(to.meta.module)) return { name: 'dashboard' }
  if (to.meta.superAdmin && !session.isSuperAdmin) return { name: 'dashboard' }
  if (to.meta.permission && !session.hasPermission(to.meta.permission)) return { name: 'dashboard' }
})

export default router
