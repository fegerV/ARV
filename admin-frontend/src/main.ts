import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createPinia } from 'pinia'
import { createApp } from 'vue'

import App from './App.vue'
import router from './router'
import './assets/main.css'

const savedTheme = localStorage.getItem('admin-v2-theme')
document.documentElement.classList.toggle('dark', savedTheme !== 'light')

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: (count, error) => !(typeof error === 'object' && error && 'status' in error && (error as { status: number }).status < 500) && count < 2,
      refetchOnWindowFocus: false,
    },
  },
})

const app = createApp(App)
  .use(createPinia())
  .use(VueQueryPlugin, { queryClient })
  .use(router)

void router.isReady().then(() => app.mount('#app'))
