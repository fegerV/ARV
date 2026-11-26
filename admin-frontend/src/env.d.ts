/// <reference types="vite/client" />

import 'vue-router'

declare module 'vue-router' {
  interface RouteMeta {
    permission?: string
    module?: string
    superAdmin?: boolean
  }
}
