import { computed, reactive, ref, watch } from 'vue'
import type { LocationQuery } from 'vue-router'
import { useRoute, useRouter } from 'vue-router'

/** Sizes accepted by both the companies and projects APIs. */
export const PAGE_SIZES = [20, 50, 100]

export interface ListStateOptions {
  /** Known filter keys and their empty defaults. */
  filters?: Record<string, string>
  /** Keys whose values are applied after a short debounce. */
  searchKeys?: string[]
  debounce?: number
  pageSize?: number
  /** Mirror filters, page and page size into the URL (default: true). */
  syncUrl?: boolean
}

function sameQuery(a: Record<string, string | number>, b: LocationQuery): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)])
  for (const key of keys) {
    const left = String(a[key] ?? '')
    const right = Array.isArray(b[key]) ? String(b[key][0] ?? '') : String(b[key] ?? '')
    if (left !== right) return false
  }
  return true
}

/**
 * Shared pagination/filter state for list views.
 *
 * Filters live in two layers: `filters` is what the user typed, `applied` is
 * what the API query uses. Only the latter is written to the URL, so a
 * half-typed search never becomes a shareable link.
 */
export function useListState(options: ListStateOptions = {}) {
  const route = useRoute()
  const router = useRouter()
  const defaults = { ...(options.filters || {}) }
  const known = Object.keys(defaults)
  const searchKeys = new Set(options.searchKeys || ['search'])
  const debounceMs = options.debounce ?? 300
  const syncUrl = options.syncUrl !== false

  function fromQuery(query: LocationQuery): Record<string, string> {
    const values: Record<string, string> = {}
    for (const key of known) {
      const value = query[key]
      if (typeof value === 'string') values[key] = value
    }
    return values
  }

  const initial = { ...defaults, ...(syncUrl ? fromQuery(route.query) : {}) }
  const page = ref(syncUrl ? Math.max(1, Number(route.query.page) || 1) : 1)
  const querySize = Number(route.query.page_size)
  const pageSize = ref(
    syncUrl && PAGE_SIZES.includes(querySize) ? querySize : options.pageSize || 20,
  )
  const filters = reactive<Record<string, string>>({ ...initial })
  const applied = reactive<Record<string, string>>({ ...initial })
  const timers = new Map<string, number>()

  function writeUrl() {
    if (!syncUrl) return
    const next: Record<string, string | number> = {}
    for (const [key, value] of Object.entries(applied)) {
      if (value) next[key] = value
    }
    if (page.value > 1) next.page = page.value
    if (pageSize.value !== 20) next.page_size = pageSize.value
    if (!sameQuery(next, route.query)) void router.replace({ query: next })
  }

  function apply(key: string, value: string) {
    if (applied[key] === value) return
    applied[key] = value
    page.value = 1
    writeUrl()
  }

  function setFilter(key: string, value: string) {
    filters[key] = value
    const pending = timers.get(key)
    if (pending) window.clearTimeout(pending)
    if (searchKeys.has(key)) {
      timers.set(key, window.setTimeout(() => {
        timers.delete(key)
        apply(key, value.trim())
      }, debounceMs))
    } else {
      apply(key, value)
    }
  }

  function setPage(next: number) {
    if (next === page.value || next < 1) return
    page.value = next
    writeUrl()
  }

  function setPageSize(next: number) {
    if (!PAGE_SIZES.includes(next)) return
    pageSize.value = next
    page.value = 1
    writeUrl()
  }

  function reset() {
    for (const key of known) {
      filters[key] = defaults[key]
      applied[key] = defaults[key]
    }
    page.value = 1
    writeUrl()
  }

  // Browser back/forward and links pasted into the address bar.
  watch(() => route.query, (query) => {
    if (!syncUrl) return
    const incoming = fromQuery(query)
    for (const key of known) {
      const value = incoming[key] ?? ''
      if (applied[key] !== value) {
        applied[key] = value
        filters[key] = value
      }
    }
    const nextPage = Math.max(1, Number(query.page) || 1)
    if (page.value !== nextPage) page.value = nextPage
    const nextSize = Number(query.page_size)
    if (PAGE_SIZES.includes(nextSize) && pageSize.value !== nextSize) pageSize.value = nextSize
  })

  const params = computed<Record<string, string | number>>(() => {
    const result: Record<string, string | number> = {
      page: page.value,
      page_size: pageSize.value,
    }
    for (const [key, value] of Object.entries(applied)) {
      if (value !== '' && value != null) result[key] = value
    }
    return result
  })

  return { page, pageSize, filters, applied, params, setFilter, setPage, setPageSize, reset }
}
