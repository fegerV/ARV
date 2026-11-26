import { defineStore } from 'pinia'

import { api } from '@/lib/api'
import type { Bootstrap } from '@/types'

export const useSessionStore = defineStore('session', {
  state: () => ({
    bootstrap: null as Bootstrap | null,
    loading: false,
    loaded: false,
    error: null as string | null,
    dark: localStorage.getItem('admin-v2-theme') !== 'light',
    sidebarOpen: false,
  }),
  getters: {
    user: (state) => state.bootstrap?.user || null,
    site: (state) => state.bootstrap?.site || null,
    isSuperAdmin: (state) => Boolean(state.bootstrap?.user.is_super_admin),
    hasPermission: (state) => (permission: string) => {
      const permissions = state.bootstrap?.permissions || []
      return permissions.includes('*') || permissions.includes(permission)
    },
    hasModule: (state) => (module: string) => (state.bootstrap?.available_modules || []).includes(module),
  },
  actions: {
    async load() {
      if (this.loading || this.loaded) return
      this.loading = true
      this.error = null
      try {
        this.bootstrap = await api<Bootstrap>('/api/admin-v2/bootstrap')
        this.loaded = true
        document.title = `${this.bootstrap.site.title} — Администрирование`
      } catch (error) {
        this.error = error instanceof Error ? error.message : 'Не удалось запустить административную панель'
        throw error
      } finally {
        this.loading = false
      }
    },
    retry() {
      this.loaded = false
      this.error = null
      window.location.reload()
    },
    toggleTheme() {
      this.dark = !this.dark
      localStorage.setItem('admin-v2-theme', this.dark ? 'dark' : 'light')
      document.documentElement.classList.toggle('dark', this.dark)
    },
    async logout() {
      await api('/api/auth/logout', { method: 'POST' })
      window.location.assign('/admin/login?next=/admin-v2')
    },
  },
})
