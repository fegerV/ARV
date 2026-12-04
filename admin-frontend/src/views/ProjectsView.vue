<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { FolderKanban, Pencil, Plus, Search, Trash2 } from '@lucide/vue'
import { computed, reactive, ref } from 'vue'

import AppModal from '@/components/AppModal.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SkeletonTable from '@/components/SkeletonTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { useListState } from '@/composables/useListState'
import { api, query } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { useSessionStore } from '@/stores/session'
import type { OptionsResponse, Paginated, Project } from '@/types'

const queryClient = useQueryClient()
const session = useSessionStore()
const list = useListState({ filters: { search: '', company_id: '', status: '' }, searchKeys: ['search'] })
const { filters, params, setFilter, setPage, setPageSize } = list

const companies = useQuery({
  queryKey: ['company-options'],
  queryFn: () => api<OptionsResponse>('/api/admin-v2/options/companies'),
  staleTime: 300_000,
})
const projects = useQuery({
  queryKey: ['projects', params.value],
  queryFn: () => api<Paginated<Project>>(`/api/projects${query(params.value)}`),
  placeholderData: (previous) => previous,
})

const companyNames = computed(() => new Map((companies.data.value?.items || []).map((item) => [Number(item.id), item.name])))
function companyName(id: string | number): string {
  return companyNames.value.get(Number(id)) || `Компания #${id}`
}

const modalOpen = ref(false)
const editing = ref<Project | null>(null)
const formError = ref('')
const form = reactive({ name: '', company_id: '', status: 'active' })

const save = useMutation({
  mutationFn: () => api<Project>(
    editing.value ? `/api/projects/${editing.value.id}` : '/api/projects',
    {
      method: editing.value ? 'PUT' : 'POST',
      body: JSON.stringify(
        editing.value
          ? { name: form.name, status: form.status }
          : { name: form.name, status: form.status, company_id: Number(form.company_id) },
      ),
    },
  ),
  onSuccess: async () => {
    modalOpen.value = false
    toast.success(editing.value ? 'Проект обновлён' : 'Проект создан')
    await queryClient.invalidateQueries({ queryKey: ['projects'] })
  },
  onError: (error) => { formError.value = error.message },
})

const remove = useMutation({
  mutationFn: (id: string | number) => api(`/api/projects/${id}`, { method: 'DELETE' }),
  onSuccess: async () => {
    toast.success('Проект удалён')
    await queryClient.invalidateQueries({ queryKey: ['projects'] })
  },
  onError: (error) => toast.error(error.message),
})

function openCreate() {
  editing.value = null
  Object.assign(form, {
    name: '',
    company_id: filters.company_id || String(companies.data.value?.items[0]?.id || ''),
    status: 'active',
  })
  formError.value = ''
  modalOpen.value = true
}

function openEdit(project: Project) {
  editing.value = project
  Object.assign(form, { name: project.name, company_id: String(project.company_id), status: project.status })
  formError.value = ''
  modalOpen.value = true
}

async function confirmRemove(project: Project) {
  const accepted = await confirm({
    title: 'Удалить проект?',
    message: `«${project.name}» и связанный AR-контент будут удалены. Это действие нельзя отменить.`,
    confirmLabel: 'Удалить проект',
  })
  if (accepted) await remove.mutateAsync(project.id)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Структура контента"
      title="Проекты"
      description="Группируйте AR-материалы по клиентам, кампаниям и площадкам."
    >
      <button v-if="session.hasPermission('project.manage')" class="button button-primary" @click="openCreate"><Plus :size="17" /> Новый проект</button>
    </PageHeader>

    <div class="toolbar">
      <label class="search-field"><Search :size="18" /><input v-model="filters.search" placeholder="Название проекта" /></label>
      <select :value="filters.company_id" @change="setFilter('company_id', ($event.target as HTMLSelectElement).value)">
        <option value="">Все компании</option>
        <option v-for="company in companies.data.value?.items" :key="company.id" :value="company.id">{{ company.name }}</option>
      </select>
      <select :value="filters.status" @change="setFilter('status', ($event.target as HTMLSelectElement).value)">
        <option value="">Все статусы</option>
        <option value="active">Активные</option>
        <option value="inactive">Неактивные</option>
      </select>
      <span class="toolbar-count">{{ projects.data.value?.total ?? '—' }} проектов</span>
    </div>

    <section class="card">
      <PageState v-if="projects.isError.value" :error="projects.error.value?.message" @retry="projects.refetch()" />
      <PageState
        v-else-if="!projects.isLoading.value && !projects.data.value?.items.length"
        empty
        empty-title="Проекты не найдены"
        empty-text="Измените фильтры или создайте новый проект."
      >
        <button v-if="session.hasPermission('project.manage')" class="button button-primary" @click="openCreate">Создать проект</button>
      </PageState>
      <template v-else-if="projects.data.value">
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Проект</th><th>Компания</th><th>AR-контент</th><th>Статус</th><th>Создан</th><th></th></tr></thead>
            <tbody>
              <tr v-for="project in projects.data.value.items" :key="project.id">
                <td>
                  <div class="cell-main">
                    <span class="cell-avatar"><FolderKanban :size="18" /></span>
                    <span class="cell-copy"><strong>{{ project.name }}</strong><span>ID {{ project.id }}</span></span>
                  </div>
                </td>
                <td>{{ companyName(project.company_id) }}</td>
                <td class="numeric">{{ project.ar_content_count }}</td>
                <td><StatusBadge :status="project.status" /></td>
                <td>{{ formatDate(project.created_at) }}</td>
                <td>
                  <div class="table-actions">
                    <button v-if="session.hasPermission('project.manage')" class="icon-button" aria-label="Редактировать" @click="openEdit(project)"><Pencil :size="16" /></button>
                    <button v-if="session.hasPermission('project.manage')" class="icon-button danger-icon" :disabled="remove.isPending.value" aria-label="Удалить" @click="confirmRemove(project)"><Trash2 :size="16" /></button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <PaginationBar
          :page="projects.data.value.page"
          :total-pages="projects.data.value.total_pages"
          :total="projects.data.value.total"
          :page-size="projects.data.value.page_size"
          unit="проектов"
          @change="setPage"
          @page-size="setPageSize"
        />
      </template>
      <SkeletonTable v-if="projects.isLoading.value" :rows="7" :columns="6" />
    </section>

    <AppModal
      :open="modalOpen"
      :title="editing ? 'Редактировать проект' : 'Новый проект'"
      description="Проект всегда принадлежит одной компании"
      @close="modalOpen = false"
    >
      <form id="project-form" class="form-grid" @submit.prevent="save.mutate()">
        <div v-if="formError" class="alert alert-error form-group full">{{ formError }}</div>
        <label class="form-group full"><span>Название *</span><input v-model="form.name" class="field" required maxlength="255" /></label>
        <label class="form-group">
          <span>Компания *</span>
          <select v-model="form.company_id" class="field" required :disabled="Boolean(editing)">
            <option value="" disabled>Выберите компанию</option>
            <option v-for="company in companies.data.value?.items" :key="company.id" :value="company.id">{{ company.name }}</option>
          </select>
        </label>
        <label class="form-group"><span>Статус</span><select v-model="form.status" class="field"><option value="active">Активен</option><option value="inactive">Неактивен</option></select></label>
      </form>
      <template #footer>
        <button type="button" class="button button-secondary" @click="modalOpen = false">Отмена</button>
        <button form="project-form" type="submit" class="button button-primary" :disabled="save.isPending.value">
          {{ save.isPending.value ? 'Сохраняем…' : 'Сохранить' }}
        </button>
      </template>
    </AppModal>
  </div>
</template>
