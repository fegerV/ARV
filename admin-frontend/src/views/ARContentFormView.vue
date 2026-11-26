<script setup lang="ts">
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ArrowLeft, CheckCircle2, Image, Save, Upload, Video } from '@lucide/vue'
import { computed, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import { toast } from '@/composables/useFeedback'
import { api, upload } from '@/lib/api'
import type { ARContent, OptionsResponse } from '@/types'

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()
const id = computed(() => (route.params.id ? Number(route.params.id) : null))
const editing = computed(() => Boolean(id.value))

const saving = ref(false)
const progress = ref(0)
const error = ref('')
const photo = ref<File | null>(null)
const video = ref<File | null>(null)
const photoPreview = ref('')
const form = reactive({
  company_id: '',
  project_id: '',
  customer_name: '',
  customer_phone: '',
  customer_email: '',
  duration_years: 30,
  status: 'ready',
  auto_enhance: true,
})

const companies = useQuery({
  queryKey: ['company-options'],
  queryFn: () => api<OptionsResponse>('/api/admin-v2/options/companies'),
  staleTime: 300_000,
})
const projects = useQuery({
  queryKey: computed(() => ['project-options', form.company_id]),
  queryFn: () => form.company_id
    ? api<OptionsResponse>(`/api/admin-v2/options/projects?company_id=${form.company_id}`)
    : Promise.resolve({ items: [] }),
  enabled: computed(() => Boolean(form.company_id)),
  staleTime: 300_000,
})
const detail = useQuery({
  queryKey: computed(() => ['ar-content-detail', id.value]),
  queryFn: () => api<ARContent>(`/api/ar-content/${id.value}`),
  enabled: editing,
})

watch(() => detail.data.value, (value) => {
  if (!value) return
  Object.assign(form, {
    company_id: String(value.company_id),
    project_id: String(value.project_id),
    customer_name: value.customer_name || '',
    customer_phone: value.customer_phone || '',
    customer_email: value.customer_email || '',
    duration_years: value.duration_years || 30,
    status: value.status || 'ready',
  })
  photoPreview.value = value.photo_url || ''
}, { immediate: true })

watch(() => form.company_id, () => { if (!editing.value) form.project_id = '' })

let objectUrl: string | null = null
watch(photo, (file) => {
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  objectUrl = file ? URL.createObjectURL(file) : null
  photoPreview.value = objectUrl || detail.data.value?.photo_url || ''
})

function onPhoto(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null
  if (file && file.size > 10 * 1024 * 1024) {
    error.value = 'Изображение не должно превышать 10 МБ'
    return
  }
  photo.value = file
}

function onVideo(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0] || null
  if (file && file.size > 100 * 1024 * 1024) {
    error.value = 'Видео не должно превышать 100 МБ'
    return
  }
  video.value = file
}

const checklist = computed(() => [
  { label: 'Компания и проект', done: Boolean(form.company_id && form.project_id) },
  { label: 'Данные заказчика', done: Boolean(form.customer_name.trim()) },
  { label: 'Портрет-маркер', done: Boolean(photo.value || editing.value) },
  { label: 'Видеоматериал', done: Boolean(video.value || editing.value) },
])

async function submit() {
  error.value = ''
  if (!form.company_id || !form.project_id || !form.customer_name.trim()) {
    error.value = 'Заполните компанию, проект и имя заказчика'
    return
  }
  if (!editing.value && (!photo.value || !video.value)) {
    error.value = 'Для нового материала нужны портрет и видео'
    return
  }

  saving.value = true
  progress.value = 0
  try {
    if (editing.value && id.value) {
      const base = `/api/companies/${form.company_id}/projects/${form.project_id}/ar-content/${id.value}`
      await api(base, {
        method: 'PUT',
        body: JSON.stringify({
          customer_name: form.customer_name.trim(),
          customer_phone: form.customer_phone || null,
          customer_email: form.customer_email || null,
          duration_years: Number(form.duration_years),
          status: form.status,
        }),
      })
      if (photo.value) {
        const data = new FormData()
        data.append('photo', photo.value)
        await upload(`${base}/photo`, 'PATCH', data, (value) => { progress.value = value })
      }
      if (video.value) {
        const data = new FormData()
        data.append('video', video.value)
        await upload(`${base}/video`, 'PATCH', data, (value) => { progress.value = value })
      }
      toast.success('Материал обновлён')
      await queryClient.invalidateQueries({ queryKey: ['ar-content-detail', id.value] })
      await router.push(`/content/${id.value}`)
    } else {
      const data = new FormData()
      data.append('customer_name', form.customer_name.trim())
      data.append('customer_phone', form.customer_phone)
      data.append('customer_email', form.customer_email)
      data.append('duration_years', String(form.duration_years))
      data.append('auto_enhance', String(form.auto_enhance))
      data.append('photo_file', photo.value as File)
      data.append('video_file', video.value as File)
      const created = await upload<{ id: number }>(
        `/api/companies/${form.company_id}/projects/${form.project_id}/ar-content`,
        'POST',
        data,
        (value) => { progress.value = value },
      )
      toast.success('AR-контент создан')
      await queryClient.invalidateQueries({ queryKey: ['ar-content'] })
      await router.replace(`/content/${created.id}`)
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Не удалось сохранить материал'
    toast.error(error.value)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="detail-titlebar">
      <RouterLink class="icon-button" :to="editing ? `/content/${id}` : '/content'" aria-label="Назад">
        <ArrowLeft :size="18" />
      </RouterLink>
      <div>
        <p class="eyebrow">{{ editing ? 'Редактирование' : 'Новый материал' }}</p>
        <h1>{{ editing ? detail.data.value?.order_number || 'AR-контент' : 'Создание AR-контента' }}</h1>
      </div>
      <div class="page-actions">
        <button class="button button-primary" :disabled="saving" @click="submit">
          <Save :size="16" /> {{ saving ? 'Сохраняем…' : 'Сохранить' }}
        </button>
      </div>
    </div>

    <PageState v-if="editing && detail.isLoading.value" loading />
    <form v-else class="editor-layout" @submit.prevent="submit">
      <div class="stack">
        <section class="card">
          <div class="card-header"><div><h2>Компания и проект</h2><p>Выберите место размещения материала</p></div></div>
          <div class="card-body form-grid">
            <label class="form-group">
              <span>Компания *</span>
              <select v-model="form.company_id" class="field" required :disabled="editing">
                <option value="" disabled>Выберите компанию</option>
                <option v-for="company in companies.data.value?.items" :key="company.id" :value="company.id">{{ company.name }}</option>
              </select>
            </label>
            <label class="form-group">
              <span>Проект *</span>
              <select v-model="form.project_id" class="field" required>
                <option value="" disabled>Выберите проект</option>
                <option v-for="project in projects.data.value?.items" :key="project.id" :value="project.id">{{ project.name }}</option>
              </select>
            </label>
          </div>
        </section>

        <section class="card">
          <div class="card-header"><div><h2>Заказчик</h2><p>Данные для поиска и связи</p></div></div>
          <div class="card-body form-grid">
            <label class="form-group full"><span>Имя заказчика *</span><input v-model="form.customer_name" class="field" required maxlength="255" /></label>
            <label class="form-group"><span>Телефон</span><input v-model="form.customer_phone" class="field" inputmode="tel" /></label>
            <label class="form-group"><span>Email</span><input v-model="form.customer_email" class="field" type="email" /></label>
            <label class="form-group"><span>Срок подписки, лет</span><input v-model.number="form.duration_years" class="field" type="number" min="1" max="100" /></label>
            <label v-if="editing" class="form-group">
              <span>Статус</span>
              <select v-model="form.status" class="field">
                <option value="ready">Готов</option><option value="active">Активен</option>
                <option value="pending">Ожидание</option><option value="archived">Архив</option><option value="failed">Ошибка</option>
              </select>
            </label>
          </div>
        </section>

        <section class="card">
          <div class="card-header"><div><h2>Медиафайлы</h2><p>Портрет используется как AR-маркер, видео отображается поверх него</p></div></div>
          <div class="card-body upload-grid">
            <label class="upload-zone">
              <input type="file" accept="image/jpeg,image/png" @change="onPhoto" />
              <span v-if="photoPreview" class="upload-preview"><img :src="photoPreview" alt="Предпросмотр" /></span>
              <Image v-else :size="28" />
              <strong>{{ photo?.name || (editing ? 'Заменить портрет' : 'Выбрать портрет') }}</strong>
              <span>JPEG или PNG, до 10 МБ</span>
            </label>
            <label class="upload-zone">
              <input type="file" accept="video/mp4,video/webm,video/quicktime" @change="onVideo" />
              <Video :size="28" />
              <strong>{{ video?.name || (editing ? 'Заменить видео' : 'Выбрать видео') }}</strong>
              <span>MP4, WebM или MOV, до 100 МБ</span>
            </label>
          </div>
          <div v-if="!editing" class="card-body compact">
            <label class="switch-row">
              <span class="switch-copy"><strong>Автоматически улучшить маркер</strong><span>Сервер повысит контраст и резкость слабого изображения</span></span>
              <input v-model="form.auto_enhance" class="switch" type="checkbox" />
            </label>
          </div>
        </section>
      </div>

      <aside class="stack">
        <section class="card sticky-summary">
          <div class="card-header"><h3>Готовность</h3></div>
          <div class="card-body checklist">
            <div v-for="item in checklist" :key="item.label" :class="{ done: item.done }">
              <CheckCircle2 :size="17" /> {{ item.label }}
            </div>
            <div v-if="error" class="alert alert-error">{{ error }}</div>
            <div v-if="saving" class="upload-progress">
              <div class="progress"><span :style="{ width: `${progress}%` }" /></div>
              <span><Upload :size="15" /> {{ progress < 100 ? `Загрузка ${progress}%` : 'Обработка на сервере…' }}</span>
            </div>
            <button class="button button-primary full-button" :disabled="saving" @click="submit">
              <Save :size="16" /> {{ saving ? 'Сохраняем…' : 'Сохранить материал' }}
            </button>
          </div>
        </section>
      </aside>
    </form>
  </div>
</template>
