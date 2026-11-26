import { defineStore } from 'pinia'

import { api } from '@/lib/api'
import type { Bootstrap } from '@/types'

export const useSessionStore = defineStore('session', {
  state: () => ({
    bootstrap: null as Bootstrap | null,
    loading: false,
    loaded: false,
    dark: localStorage.getItem('admin-v2-theme') !== 'light',
    sidebarOpen: false,
  }),
  getters: {
    user: (state) => state.bootstrap?.user || null,
    site: (state) => state.bootstrap?.site || null,
    isSuperAdmin: (state) => Boolean(state.bootstrap?.user.is_super_admin),
  },
  actions: {
    async load() {
      if (this.loading || this.loaded) return
      this.loading = true
      try {
        this.bootstrap = await api<Bootstrap>('/api/admin-v2/bootstrap')
        this.loaded = true
        document.title = `${this.bootstrap.site.title} — Администрирование`
      } finally {
        this.loading = false
      }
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
