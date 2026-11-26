import { createRouter, createWebHistory } from 'vue-router'

import { useSessionStore } from '@/stores/session'

const router = createRouter({
  history: createWebHistory('/admin-v2/'),
  scrollBehavior: () => ({ top: 0 }),
  routes: [
    { path: '/', name: 'dashboard', component: () => import('@/views/DashboardView.vue') },
    { path: '/companies', name: 'companies', component: () => import('@/views/CompaniesView.vue') },
    { path: '/projects', name: 'projects', component: () => import('@/views/ProjectsView.vue') },
    { path: '/content', name: 'content', component: () => import('@/views/ARContentView.vue') },
    { path: '/content/new', name: 'content-new', component: () => import('@/views/ARContentFormView.vue') },
    { path: '/content/:id', name: 'content-detail', component: () => import('@/views/ARContentDetailView.vue') },
    { path: '/content/:id/edit', name: 'content-edit', component: () => import('@/views/ARContentFormView.vue') },
    { path: '/analytics', name: 'analytics', component: () => import('@/views/AnalyticsView.vue') },
    { path: '/notifications', name: 'notifications', component: () => import('@/views/NotificationsView.vue') },
    { path: '/storage', name: 'storage', component: () => import('@/views/StorageView.vue') },
    { path: '/backups', name: 'backups', component: () => import('@/views/BackupsView.vue'), meta: { superAdmin: true } },
    { path: '/logs', name: 'logs', component: () => import('@/views/LogsView.vue'), meta: { superAdmin: true } },
    { path: '/settings', name: 'settings', component: () => import('@/views/SettingsView.vue'), meta: { superAdmin: true } },
    { path: '/:pathMatch(.*)*', name: 'not-found', component: () => import('@/views/NotFoundView.vue') },
  ],
})

router.beforeEach(async (to) => {
  const session = useSessionStore()
  if (!session.loaded) {
    try {
      await session.load()
    } catch (error) {
      if (typeof error === 'object' && error && 'status' in error && (error as { status: number }).status === 401) {
        const next = encodeURIComponent(`/admin-v2${to.fullPath === '/' ? '' : to.fullPath}`)
        window.location.assign(`/admin/login?next=${next}`)
        return false
      }
      throw error
    }
  }
  if (to.meta.superAdmin && !session.isSuperAdmin) return { name: 'dashboard' }
})

export default router
