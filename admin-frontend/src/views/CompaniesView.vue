<script setup lang="ts">
import { useMutation, useQuery, useQueryClient } from '@tanstack/vue-query'
import { Pencil, Plus, Search, Trash2 } from '@lucide/vue'
import { reactive, ref } from 'vue'

import AppModal from '@/components/AppModal.vue'
import PageHeader from '@/components/PageHeader.vue'
import PageState from '@/components/PageState.vue'
import PaginationBar from '@/components/PaginationBar.vue'
import SkeletonTable from '@/components/SkeletonTable.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { useListState } from '@/composables/useListState'
import { api, query } from '@/lib/api'
import { formatDate, initials } from '@/lib/format'
import { useSessionStore } from '@/stores/session'
import type { Company, Paginated } from '@/types'

const queryClient = useQueryClient()
const session = useSessionStore()
const list = useListState({ filters: { search: '', status: '' }, searchKeys: ['search'] })
const { filters, params, setFilter, setPage, setPageSize } = list

const companies = useQuery({
  queryKey: ['companies', params.value],
  queryFn: () => api<Paginated<Company>>(`/api/companies${query(params.value)}`),
  placeholderData: (previous) => previous,
})

const modalOpen = ref(false)
const editing = ref<Company | null>(null)
const formError = ref('')
const form = reactive({ name: '', contact_email: '', status: 'active', storage_provider: 'local' })

const save = useMutation({
  mutationFn: () => api<Company>(
    editing.value ? `/api/companies/${editing.value.id}` : '/api/companies',
    {
      method: editing.value ? 'PUT' : 'POST',
      body: JSON.stringify({ ...form, contact_email: form.contact_email || null }),
    },
  ),
  onSuccess: async () => {
    modalOpen.value = false
    toast.success(editing.value ? 'Компания обновлена' : 'Компания создана')
    await queryClient.invalidateQueries({ queryKey: ['companies'] })
    await queryClient.invalidateQueries({ queryKey: ['company-options'] })
  },
  onError: (error) => { formError.value = error.message },
})

const remove = useMutation({
  mutationFn: (id: string) => api(`/api/companies/${id}`, { method: 'DELETE' }),
  onSuccess: async () => {
    toast.success('Компания удалена')
    await queryClient.invalidateQueries({ queryKey: ['companies'] })
  },
  onError: (error) => toast.error(error.message),
})

function openCreate() {
  editing.value = null
  Object.assign(form, { name: '', contact_email: '', status: 'active', storage_provider: 'local' })
  formError.value = ''
  modalOpen.value = true
}

function openEdit(company: Company) {
  editing.value = company
  Object.assign(form, {
    name: company.name,
    contact_email: company.contact_email || '',
    status: company.status,
    storage_provider: company.storage_provider || 'local',
  })
  formError.value = ''
  modalOpen.value = true
}

async function confirmRemove(company: Company) {
  const accepted = await confirm({
    title: 'Удалить компанию?',
    message: `«${company.name}» и все её проекты и AR-материалы будут удалены. Это действие нельзя отменить.`,
    confirmLabel: 'Удалить компанию',
  })
  if (accepted) await remove.mutateAsync(company.id)
}
</script>

<template>
  <div>
    <PageHeader
      eyebrow="Клиенты платформы"
      title="Компании"
      description="Управляйте организациями, их проектами и способом хранения данных."
    >
      <button v-if="session.isSuperAdmin" class="button button-primary" @click="openCreate">
        <Plus :size="17" /> Добавить компанию
      </button>
    </PageHeader>

    <div class="toolbar">
      <label class="search-field"><Search :size="18" /><input v-model="filters.search" placeholder="Название или контактный email" /></label>
      <select :value="filters.status" @change="setFilter('status', ($event.target as HTMLSelectElement).value)">
        <option value="">Все статусы</option>
        <option value="active">Активные</option>
        <option value="inactive">Неактивные</option>
      </select>
      <span class="toolbar-count">{{ companies.data.value?.total ?? '—' }} компаний</span>
    </div>

    <section class="card">
      <PageState
        v-if="companies.isError.value"
        :error="companies.error.value?.message"
        @retry="companies.refetch()"
      />
      <PageState
        v-else-if="!companies.isLoading.value && !companies.data.value?.items.length"
        empty
        empty-title="Компании не найдены"
        empty-text="Измените фильтры или создайте новую компанию."
      >
        <button v-if="session.isSuperAdmin" class="button button-primary" @click="openCreate">Добавить компанию</button>
      </PageState>
      <template v-else-if="companies.data.value">
        <div class="table-wrap">
          <table class="data-table">
            <thead><tr><th>Компания</th><th>Хранилище</th><th>Проекты</th><th>Статус</th><th>Создана</th><th></th></tr></thead>
            <tbody>
              <tr v-for="company in companies.data.value.items" :key="company.id">
                <td>
                  <div class="cell-main">
                    <span class="cell-avatar">{{ initials(company.name) }}</span>
                    <span class="cell-copy"><strong>{{ company.name }}</strong><span>{{ company.contact_email || 'Email не указан' }}</span></span>
                  </div>
                </td>
                <td>{{ company.storage_provider === 'yandex_disk' ? 'Яндекс Диск' : 'Локальное' }}</td>
                <td class="numeric">{{ company.projects_count }}</td>
                <td><StatusBadge :status="company.status" /></td>
                <td>{{ formatDate(company.created_at) }}</td>
                <td>
                  <div class="table-actions">
                    <button v-if="session.hasPermission('organization.manage')" class="icon-button" aria-label="Редактировать" @click="openEdit(company)"><Pencil :size="16" /></button>
                    <button v-if="session.isSuperAdmin" class="icon-button danger-icon" :disabled="remove.isPending.value" aria-label="Удалить" @click="confirmRemove(company)"><Trash2 :size="16" /></button>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <PaginationBar
          :page="companies.data.value.page"
          :total-pages="companies.data.value.total_pages"
          :total="companies.data.value.total"
          :page-size="companies.data.value.page_size"
          @change="setPage"
          @page-size="setPageSize"
        />
      </template>
      <SkeletonTable v-if="companies.isLoading.value" :rows="7" :columns="6" />
    </section>

    <AppModal
      :open="modalOpen"
      :title="editing ? 'Редактировать компанию' : 'Новая компания'"
      description="Основная информация и провайдер хранения"
      @close="modalOpen = false"
    >
      <form id="company-form" class="form-grid" @submit.prevent="save.mutate()">
        <div v-if="formError" class="alert alert-error form-group full">{{ formError }}</div>
        <label class="form-group full"><span>Название *</span><input v-model="form.name" class="field" required maxlength="255" /></label>
        <label class="form-group"><span>Контактный email</span><input v-model="form.contact_email" class="field" type="email" /></label>
        <label class="form-group"><span>Статус</span><select v-model="form.status" class="field"><option value="active">Активна</option><option value="inactive">Неактивна</option></select></label>
        <label class="form-group full"><span>Хранилище</span><select v-model="form.storage_provider" class="field"><option value="local">Локальное хранилище</option><option value="yandex_disk">Яндекс Диск</option></select></label>
      </form>
      <template #footer>
        <button type="button" class="button button-secondary" @click="modalOpen = false">Отмена</button>
        <button form="company-form" type="submit" class="button button-primary" :disabled="save.isPending.value">
          {{ save.isPending.value ? 'Сохраняем…' : 'Сохранить' }}
        </button>
      </template>
    </AppModal>
  </div>
</template>
