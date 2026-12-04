<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { RotateCcw, Save } from '@lucide/vue'
import { computed, ref, watch } from 'vue'

import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { settingsSections, type SettingsField } from '@/data/settingsSchema'
import { api } from '@/lib/api'
import type { SettingsData } from '@/types'

const queryClient = useQueryClient()
const active = ref('general')
const draft = ref<SettingsData>({})

// The query cache holds Vue proxies, which structuredClone refuses to copy.
// Settings are plain JSON, so a JSON round-trip is both safe and sufficient.
function cloneSettings<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

const settingsQuery = useQuery({
  queryKey: ['settings'],
  queryFn: () => api<SettingsData>('/api/admin-v2/settings'),
  staleTime: 60_000,
})

watch(() => settingsQuery.data.value, (value) => {
  if (value) draft.value = cloneSettings(value)
}, { immediate: true })

const section = computed(() => settingsSections.find((item) => item.key === active.value) || settingsSections[0])
const dirty = computed(() => JSON.stringify(draft.value[active.value] ?? {}) !== JSON.stringify(settingsQuery.data.value?.[active.value] ?? {}))
// Sections are saved one at a time, so a dirty section must be visible in the
// navigation — otherwise the unsaved state disappears on the next click.
const dirtySections = computed(() => new Set(settingsSections
  .filter((item) => JSON.stringify(draft.value[item.key] ?? {}) !== JSON.stringify(settingsQuery.data.value?.[item.key] ?? {}))
  .map((item) => item.key)))

async function selectSection(key: string) {
  if (key === active.value) return
  if (dirty.value) {
    const leave = await confirm({
      title: 'Не сохранять изменения?',
      message: `В разделе «${section.value.label}» есть несохранённые изменения. При переходе они будут потеряны.`,
      confirmLabel: 'Не сохранять',
    })
    if (!leave) return
    resetSection()
  }
  active.value = key
}

const save = useMutation({
  mutationFn: () => api(`/api/admin-v2/settings/${active.value}`, {
    method: 'PUT',
    body: JSON.stringify(draft.value[active.value]),
  }),
  onSuccess: async () => {
    toast.success('Настройки сохранены')
    await queryClient.invalidateQueries({ queryKey: ['settings'] })
  },
  onError: (error) => toast.error(error.message),
})

function value(key: string): unknown {
  return draft.value[active.value]?.[key] ?? ''
}

function update(field: SettingsField, raw: string | boolean) {
  if (!draft.value[active.value]) draft.value[active.value] = {}
  draft.value[active.value][field.key] = field.type === 'number'
    ? (raw === '' ? null : Number(raw))
    : raw
}

function resetSection() {
  draft.value[active.value] = cloneSettings(settingsQuery.data.value?.[active.value] || {})
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Конфигурация"
      title="Настройки"
      description="Параметры платформы сохранены в базе и применяются без пересборки приложения."
    >
      <button type="button" class="button button-secondary" :disabled="!dirty" @click="resetSection()">
        <RotateCcw :size="16" /> Сбросить раздел
      </button>
      <button
        type="button"
        class="button button-primary"
        :disabled="save.isPending.value || !dirty"
        @click="save.mutate()"
      >
        <Save :size="16" /> {{ save.isPending.value ? 'Сохраняем…' : 'Сохранить раздел' }}
      </button>
    </PageHeader>

    <PageState
      v-if="settingsQuery.isLoading.value || settingsQuery.isError.value"
      :loading="settingsQuery.isLoading.value"
      :error="settingsQuery.error.value?.message"
      @retry="settingsQuery.refetch()"
    />
    <template v-else>
      <div class="settings-layout">
        <nav class="settings-nav" aria-label="Разделы настроек">
          <button
            v-for="item in settingsSections"
            :key="item.key"
            type="button"
            :class="{ active: active === item.key }"
            :aria-current="active === item.key ? 'true' : undefined"
            @click="selectSection(item.key)"
          >
            <component :is="item.icon" :size="18" />
            <span><strong>{{ item.label }}</strong><small>{{ item.description }}</small></span>
            <span v-if="dirtySections.has(item.key) && active !== item.key" class="settings-dirty-dot" aria-label="Есть несохранённые изменения" />
          </button>
        </nav>

        <section class="card settings-panel">
          <div class="card-header">
            <div><h2>{{ section.label }}</h2><p>{{ section.description }}</p></div>
            <span v-if="dirty" class="filter-chip">Несохранённые изменения</span>
          </div>
          <div class="card-body settings-fields">
            <div v-if="save.isError.value" class="alert alert-error">{{ save.error.value?.message }}</div>
            <template v-for="field in section.fields" :key="field.key">
              <label v-if="field.type === 'boolean'" class="switch-row">
                <span class="switch-copy"><strong>{{ field.label }}</strong><span v-if="field.hint">{{ field.hint }}</span></span>
                <input
                  class="switch"
                  type="checkbox"
                  :checked="Boolean(value(field.key))"
                  @change="update(field, ($event.target as HTMLInputElement).checked)"
                />
              </label>
              <label v-else class="form-group">
                <span>{{ field.label }}</span>
                <select
                  v-if="field.type === 'select'"
                  class="field"
                  :value="String(value(field.key))"
                  @change="update(field, ($event.target as HTMLSelectElement).value)"
                >
                  <option v-for="option in field.options" :key="option.value" :value="option.value">{{ option.label }}</option>
                </select>
                <input
                  v-else
                  class="field"
                  :type="field.type"
                  :value="String(value(field.key) ?? '')"
                  :placeholder="field.type === 'password' ? '••••••••' : ''"
                  @input="update(field, ($event.target as HTMLInputElement).value)"
                />
                <small v-if="field.hint" class="form-hint">{{ field.hint }}</small>
              </label>
            </template>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>
