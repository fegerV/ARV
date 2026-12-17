<script setup lang="ts">
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import {
  ArrowLeft, CheckCircle2, Copy, Download, ExternalLink, Image, QrCode, Save, Trash2, Upload, Video,
} from '@lucide/vue'
import { computed, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import PageState from '@/components/PageState.vue'
import { toast } from '@/composables/useFeedback'
import { api, upload } from '@/lib/api'
import { absoluteUrl, copyText } from '@/lib/clipboard'
import type { ARContent, OptionsResponse } from '@/types'

type PhotoAnalysis = {
  recognition_probability?: number
  quality_level?: string
  recommendations?: string[]
}
type VideoCheck = {
  name: string
  preview?: string
  metadata?: Record<string, unknown> | null
  warnings: string[]
  error?: string
}
type LastContext = { company_id: string; project_id: string }
type CreatedResult = {
  unique_id?: string
  id: number
  order_number: string
  public_link: string | null
  qr_code_url: string | null
}

const LAST_CONTEXT_KEY = 'admin-v2-last-ar-context'

function readLastContext(): LastContext {
  try {
    const raw = localStorage.getItem(LAST_CONTEXT_KEY)
    if (!raw) return { company_id: '', project_id: '' }
    const value = JSON.parse(raw) as Partial<LastContext>
    return {
      company_id: typeof value.company_id === 'string' ? value.company_id : '',
      project_id: typeof value.project_id === 'string' ? value.project_id : '',
    }
  } catch {
    return { company_id: '', project_id: '' }
  }
}

function saveLastContext() {
  try {
    localStorage.setItem(LAST_CONTEXT_KEY, JSON.stringify({
      company_id: form.company_id,
      project_id: form.project_id,
    }))
  } catch {
    // Storage may be unavailable in private mode; creation must still work.
  }
}

const route = useRoute()
const router = useRouter()
const queryClient = useQueryClient()
const id = computed(() => (route.params.id ? Number(route.params.id) : null))
const editing = computed(() => Boolean(id.value))

const saving = ref(false)
const progress = ref(0)
const uploadTotal = ref(0)
const uploadDone = ref(0)
// Per-file XHR progress resets to 0 between files; the overall figure has to
// include the uploads that already finished or the bar jumps backwards.
const aggregateProgress = computed(() => {
  const total = Math.max(uploadTotal.value, 1)
  return Math.min(100, Math.round(((uploadDone.value + progress.value / 100) / total) * 100))
})
const receivedBytes = ref(0)
const requestBytes = ref<number | undefined>()
function onUploadProgress(value: number, received = 0, total?: number) {
  progress.value = value
  receivedBytes.value = received
  requestBytes.value = total
}
const byteProgress = computed(() => `Передано ${(receivedBytes.value / 1048576).toFixed(1)} МБ${requestBytes.value ? ` из ${(requestBytes.value / 1048576).toFixed(1)} МБ` : ''}`)
const error = ref('')
const photo = ref<File | null>(null)
const videos = ref<File[]>([])
const photoPreview = ref('')
const videoPreviewUrl = ref('')
const photoAnalysis = ref<PhotoAnalysis | null>(null)
const videoChecks = ref<VideoCheck[]>([])
const dragging = ref<'photo' | 'video' | null>(null)
const created = ref<CreatedResult | null>(null)
type PendingVideo = { file?: File; name: string; size: number; key: string; state: 'pending' | 'uploading' | 'done' | 'failed' }
const remaining = ref<PendingVideo[]>([])
const UPLOAD_JOURNAL = 'admin-v2-pending-videos'
// The key must exist before the request is sent: if the response is lost we
// retry with the same key and the server returns the object it already made.
const CREATE_KEY = 'admin-v2-create-key'

function createFingerprint(): string {
  return [
    form.company_id, form.project_id, form.customer_name.trim(), form.duration_years,
    photo.value?.name, photo.value?.size,
    ...videos.value.map((file) => `${file.name}:${file.size}`),
  ].join('|')
}

function createKeyFor(fingerprint: string): string {
  try {
    const saved = JSON.parse(sessionStorage.getItem(CREATE_KEY) || 'null') as
      { key?: string; fingerprint?: string } | null
    if (saved?.key && saved.fingerprint === fingerprint) return saved.key
  } catch { /* private mode */ }
  const key = crypto.randomUUID()
  try { sessionStorage.setItem(CREATE_KEY, JSON.stringify({ key, fingerprint })) } catch { /* private mode */ }
  return key
}
function persistUpload() {
  try { sessionStorage.setItem(UPLOAD_JOURNAL, JSON.stringify({ created: created.value,
    remaining: remaining.value.map(({ file, ...item }) => item) })) } catch { /* private mode */ }
}
try {
  const saved = JSON.parse(sessionStorage.getItem(UPLOAD_JOURNAL) || 'null')
  if (!editing.value && saved?.created?.id && Array.isArray(saved.remaining)) {
    created.value = saved.created
    remaining.value = saved.remaining.map((item: PendingVideo) => ({ ...item, state: item.state === 'done' ? 'done' : 'pending' }))
  }
} catch { /* invalid or unavailable journal */ }
async function sendRemaining() {
  if (!created.value) return
  for (const item of remaining.value) {
    if (item.state === 'done' || !item.file) continue
    item.state = 'uploading'
    persistUpload()
    const data = new FormData()
    data.append('videos', item.file)
    try {
      await upload(`/api/videos/ar-content/${created.value.id}/videos`, 'POST', data,
        onUploadProgress, 120_000, item.key)
      item.state = 'done'
    } catch (cause) {
      item.state = 'failed'
      error.value = cause instanceof Error ? cause.message : 'Не удалось загрузить видео'
    }
    persistUpload()
  }
}
async function retryRemaining() {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try { await sendRemaining() } finally { saving.value = false }
}
function restoreFiles(event: Event) {
  const selected = Array.from((event.target as HTMLInputElement).files || [])
  for (const item of remaining.value) {
    if (item.state !== 'done') item.file = selected.find((file) => file.name === item.name && file.size === item.size)
  }
}
const lastContext = readLastContext()
const form = reactive({
  company_id: lastContext.company_id,
  project_id: lastContext.project_id,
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
watch([() => form.company_id, () => form.project_id], ([companyId, projectId]) => {
  if (!editing.value && companyId && projectId) saveLastContext()
})

// A remembered company/project can disappear between visits. Never let stale
// IDs pass the client checklist and fail only on the server.
watch(() => companies.data.value, (data) => {
  if (!data || editing.value) return
  if (form.company_id && !data.items.some((item) => String(item.id) === form.company_id)) {
    form.company_id = ''
    form.project_id = ''
    saveLastContext()
  }
}, { immediate: true })
watch(() => projects.data.value, (data) => {
  if (!data || editing.value || !form.company_id) return
  if (form.project_id && !data.items.some((item) => String(item.id) === form.project_id)) {
    form.project_id = ''
    saveLastContext()
  }
}, { immediate: true })

let objectUrl: string | null = null
let videoObjectUrl: string | null = null
const videoUrls: string[] = []
watch(photo, (file) => {
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  objectUrl = file ? URL.createObjectURL(file) : null
  photoPreview.value = objectUrl || detail.data.value?.photo_url || ''
})
watch(videos, (files) => {
  if (videoObjectUrl) URL.revokeObjectURL(videoObjectUrl)
  videoObjectUrl = files[0] ? URL.createObjectURL(files[0]) : null
  videoPreviewUrl.value = videoObjectUrl || ''
})
onUnmounted(() => {
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  if (videoObjectUrl) URL.revokeObjectURL(videoObjectUrl)
  videoUrls.forEach((url) => URL.revokeObjectURL(url))
})

async function onPhotoFile(file: File) {
  error.value = ''
  if (file.size > 10 * 1024 * 1024) {
    error.value = 'Изображение не должно превышать 10 МБ'
    return
  }
  photo.value = file
  photoAnalysis.value = null
  const data = new FormData()
  data.append('photo_file', file)
  try {
    photoAnalysis.value = await api<PhotoAnalysis>('/api/ar-content/photo/analyze', {
      method: 'POST',
      body: data,
    })
  } catch {
    photoAnalysis.value = null
  }
}

function onPhoto(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (file) void onPhotoFile(file)
}

async function onVideoFiles(fileList: FileList | File[]) {
  error.value = ''
  for (const file of Array.from(fileList)) {
    if (file.size > 100 * 1024 * 1024) {
      error.value = `${file.name}: видео не должно превышать 100 МБ`
      continue
    }
    videos.value = [...videos.value, file]
    const preview = URL.createObjectURL(file)
    videoUrls.push(preview)
    const check: VideoCheck = { name: file.name, preview, warnings: [] }
    videoChecks.value = [...videoChecks.value, check]
    const data = new FormData()
    data.append('video_file', file)
    try {
      const result = await api<{ metadata: Record<string, unknown>; warnings: string[] }>(
        '/api/videos/validate',
        { method: 'POST', body: data },
      )
      check.metadata = result.metadata
      check.warnings = result.warnings || []
    } catch (cause) {
      check.error = cause instanceof Error ? cause.message : 'Не удалось проверить видео'
    }
  }
}

function onVideo(event: Event) {
  const files = (event.target as HTMLInputElement).files
  if (files) void onVideoFiles(files)
}

function normalizeDuration() {
  if (!form.duration_years || Number(form.duration_years) < 1) form.duration_years = 30
}

function removeVideo(index: number) {
  const [removed] = videoChecks.value.splice(index, 1)
  if (removed?.preview) URL.revokeObjectURL(removed.preview)
  const position = videoUrls.indexOf(removed?.preview || '')
  if (position >= 0) videoUrls.splice(position, 1)
  videos.value.splice(index, 1)
  error.value = ''
}

function onDrag(kind: 'photo' | 'video', event: DragEvent) {
  dragging.value = kind
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}

function onDrop(kind: 'photo' | 'video', event: DragEvent) {
  dragging.value = null
  const files = event.dataTransfer?.files
  if (!files?.length) return
  if (kind === 'photo') void onPhotoFile(files[0])
  else void onVideoFiles(files)
}

const checklist = computed(() => [
  { label: 'Компания и проект', done: Boolean(form.company_id && form.project_id) },
  { label: 'Портрет-маркер', done: Boolean(photo.value || editing.value) },
  { label: 'Видеоматериал', done: Boolean(videos.value.length || editing.value) },
])

async function submit() {
  if (saving.value || created.value) return
  error.value = ''
  if (!form.company_id || !form.project_id) {
    error.value = 'Выберите компанию и проект'
    return
  }
  if (!editing.value && (!photo.value || !videos.value.length)) {
    error.value = 'Для нового материала нужны портрет и хотя бы одно видео'
    return
  }
  if (videoChecks.value.some((check) => check.error)) {
    error.value = 'Проверьте видеофайлы перед сохранением'
    return
  }

  saving.value = true
  progress.value = 0
  uploadDone.value = 0
  const extraVideos = Math.max(0, videos.value.length - 1)
  uploadTotal.value = editing.value
    ? (photo.value ? 1 : 0) + (videos.value.length ? 1 + (extraVideos ? 1 : 0) : 0)
    : 1 + (extraVideos ? 1 : 0)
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
        await upload(`${base}/photo`, 'PATCH', data, onUploadProgress)
        uploadDone.value += 1
        progress.value = 0
      }
      if (videos.value.length) {
        const first = new FormData()
        first.append('video', videos.value[0])
        await upload(`${base}/video`, 'PATCH', first, onUploadProgress)
        uploadDone.value += 1
        progress.value = 0

        const rest = videos.value.slice(1)
        if (rest.length) {
          const extra = new FormData()
          rest.forEach((file) => extra.append('videos', file))
          await upload(
            `/api/videos/ar-content/${id.value}/videos`,
            'POST',
            extra,
            onUploadProgress,
          )
          uploadDone.value += 1
          progress.value = 0
        }
      }
      saveLastContext()
      toast.success('Материал обновлён')
      await queryClient.invalidateQueries({ queryKey: ['ar-content-detail', id.value] })
      await router.push(`/content/${id.value}`)
    } else {
      const data = new FormData()
      if (form.customer_name.trim()) data.append('customer_name', form.customer_name.trim())
      if (form.customer_phone.trim()) data.append('customer_phone', form.customer_phone.trim())
      if (form.customer_email.trim()) data.append('customer_email', form.customer_email.trim())
      data.append('duration_years', String(form.duration_years))
      data.append('auto_enhance', String(form.auto_enhance))
      data.append('photo_file', photo.value as File)
      data.append('video_file', videos.value[0] as File)
      const result = await upload<CreatedResult>(
        `/api/companies/${form.company_id}/projects/${form.project_id}/ar-content`,
        'POST',
        data,
        onUploadProgress,
        undefined,
        createKeyFor(createFingerprint()),
      )
      try { sessionStorage.removeItem(CREATE_KEY) } catch { /* private mode */ }
      uploadDone.value += 1
      progress.value = 0

      created.value = result
      remaining.value = videos.value.slice(1).map((file) => ({ file, name: file.name, size: file.size,
        key: crypto.randomUUID(), state: 'pending' as const }))
      persistUpload()
      saveLastContext()
      await sendRemaining()
      if (remaining.value.every((item) => item.state === 'done')) toast.success('AR-контент создан — QR-код готов к печати')
      await queryClient.invalidateQueries({ queryKey: ['ar-content'] })
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Не удалось сохранить материал'
    toast.error(error.value)
  } finally {
    saving.value = false
  }
}

const createdPublicUrl = () => absoluteUrl(created.value?.public_link || '')
const createdQrSvg = () => `/api/ar-content/${created.value?.id}/qr-code.svg`

function startAnother() {
  if (saving.value) return
  remaining.value = []
  sessionStorage.removeItem(UPLOAD_JOURNAL)
  try { sessionStorage.removeItem(CREATE_KEY) } catch { /* private mode */ }
  created.value = null
  photo.value = null
  videos.value = []
  // Customer details belong to the order that was just created; keeping them
  // would silently copy one buyer's name and contacts onto the next portrait.
  form.customer_name = ''
  form.customer_phone = ''
  form.customer_email = ''
  form.duration_years = 30
  videoUrls.forEach((url) => URL.revokeObjectURL(url))
  videoUrls.length = 0
  videoChecks.value = []
  photoAnalysis.value = null
  error.value = ''
  progress.value = 0
  uploadTotal.value = 0
  uploadDone.value = 0
}
</script>

<template>
  <div>
    <section v-if="created" class="card creation-success">
      <div v-if="remaining.length" class="card-body">
        <p>Портрет и первое видео сохранены. QR-код готов.</p>
        <p v-for="item in remaining" :key="item.key">{{ item.name }} — {{ { pending: 'Ожидает загрузки', uploading: 'Загружается', done: 'Загружено', failed: 'Ошибка — можно повторить' }[item.state] }}</p>
        <p v-if="error" role="alert">{{ error }}</p>
        <template v-if="remaining.some(item => item.state !== 'done')">
          <label>После обновления страницы выберите оставшиеся файлы повторно <input type="file" multiple accept="video/*" :disabled="saving" @change="restoreFiles" /></label>
          <p v-if="saving" role="status">{{ byteProgress }} · {{ progress }}%</p>
          <button class="button button-primary" :disabled="saving || !remaining.some(item => item.file && item.state !== 'done')" @click="retryRemaining">{{ saving ? 'Загрузка…' : 'Повторить оставшиеся загрузки' }}</button>
        </template>
      </div>
      <div class="card-header">
        <div><h2><CheckCircle2 :size="18" /> Материал создан</h2><p>Заказ {{ created.order_number }} — QR-код можно печатать прямо сейчас</p></div>
      </div>
      <div class="card-body creation-success-body">
        <div class="creation-qr">
          <img :src="createdQrSvg()" alt="QR-код публичного сценария" />
          <span>QR SVG для печати</span>
        </div>
        <div class="creation-actions">
          <p class="field-hint">Старый QR-код не изменится при замене фото или добавлении историй.</p>
          <div class="link-row">
            <code :title="createdPublicUrl()">{{ createdPublicUrl() || '—' }}</code>
            <button class="icon-button" :disabled="!createdPublicUrl()" aria-label="Копировать ссылку" @click="copyText(createdPublicUrl(), 'Ссылка скопирована')"><Copy :size="15" /></button>
          </div>
          <div class="row-actions">
            <a v-if="created.qr_code_url" class="button button-primary" :href="created.qr_code_url" download><Download :size="15" /> QR PNG</a>
            <a class="button button-secondary" :href="createdQrSvg()" download><Download :size="15" /> QR SVG</a>
            <a v-if="createdPublicUrl()" class="button button-secondary" :href="createdPublicUrl()" target="_blank"><ExternalLink :size="15" /> Проверить AR</a>
          </div>
          <div class="row-actions">
            <RouterLink class="button button-secondary" :to="`/content/${created.id}`"><QrCode :size="15" /> Открыть карточку</RouterLink>
            <button class="button button-ghost" type="button" :disabled="saving" @click="startAnother">Создать ещё</button>
          </div>
        </div>
      </div>
    </section>

    <template v-else>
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
              <select v-model="form.project_id" class="field" required :disabled="editing">
                <option value="" disabled>Выберите проект</option>
                <option v-for="project in projects.data.value?.items" :key="project.id" :value="project.id">{{ project.name }}</option>
              </select>
            </label>
          </div>
          <div v-if="!editing" class="card-body compact">
            <span class="field-hint">Номер заказа и QR-код будут созданы автоматически после сохранения.</span>
          </div>
        </section>

        <section class="card">
          <div class="card-header"><div><h2>Заказчик</h2><p>Необязательные данные для поиска и связи</p></div></div>
          <div class="card-body form-grid">
            <label class="form-group full"><span>Имя заказчика</span><input v-model="form.customer_name" class="field" maxlength="255" placeholder="Необязательно" /></label>
            <label class="form-group"><span>Телефон</span><input v-model="form.customer_phone" class="field" inputmode="tel" /></label>
            <label class="form-group"><span>Email</span><input v-model="form.customer_email" class="field" type="email" /></label>
            <label class="form-group"><span>Срок подписки, лет</span><input v-model.number="form.duration_years" class="field" type="number" min="1" max="100" @blur="normalizeDuration()" /></label>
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
            <label
              class="upload-zone"
              :class="{ dragover: dragging === 'photo' }"
              @dragover.prevent="onDrag('photo', $event)"
              @dragleave="dragging = null"
              @drop.prevent="onDrop('photo', $event)"
            >
              <input type="file" accept="image/jpeg,image/png" @change="onPhoto" />
              <span v-if="photoPreview" class="upload-preview"><img :src="photoPreview" alt="Предпросмотр" /></span>
              <Image v-else :size="28" />
              <strong>{{ photo?.name || (editing ? 'Заменить портрет' : 'Перетащите или выберите портрет') }}</strong>
              <span>JPEG или PNG, до 10 МБ — проверяется как AR-маркер</span>
            </label>
            <label
              class="upload-zone"
              :class="{ dragover: dragging === 'video' }"
              @dragover.prevent="onDrag('video', $event)"
              @dragleave="dragging = null"
              @drop.prevent="onDrop('video', $event)"
            >
              <input type="file" accept="video/mp4,video/webm,video/quicktime" multiple @change="onVideo" />
              <Video :size="28" />
              <strong>{{ videos.length ? `${videos.length} видео: ${videos[0].name}` : (editing ? 'Заменить первое и добавить ещё' : 'Перетащите или выберите видео') }}</strong>
              <span>MP4, WebM или MOV, до 100 МБ каждое — параметры проверяются автоматически</span>
            </label>
          </div>

          <div v-if="photoAnalysis" class="card-body compact media-checks">
            <div class="media-check">
              <strong>Проверка маркера</strong>
              <span>{{ photoAnalysis.quality_level || 'не определено' }}</span>
              <span v-if="photoAnalysis.recognition_probability !== undefined">
                Вероятность распознавания: {{ Math.round(photoAnalysis.recognition_probability * 100) }}%
              </span>
              <ul v-if="photoAnalysis.recommendations?.length">
                <li v-for="(item, index) in photoAnalysis.recommendations" :key="index">{{ item }}</li>
              </ul>
            </div>
          </div>

          <div v-if="videoChecks.length" class="card-body compact media-checks">
            <div v-for="(check, index) in videoChecks" :key="`${check.name}-${index}`" class="media-check">
              <div class="media-check-head">
                <video v-if="check.preview" class="check-video" :src="check.preview" muted preload="metadata" />
                <strong data-testid="video-check-name">{{ check.name }}</strong>
                <button type="button" class="icon-button danger-icon" aria-label="Убрать видео" @click="removeVideo(index)"><Trash2 :size="14" /></button>
              </div>
              <span v-if="check.metadata">
                {{ check.metadata.duration ? `${Number(check.metadata.duration).toFixed(1)} с, ` : '' }}
                {{ check.metadata.width }}×{{ check.metadata.height }} · {{ check.metadata.codec }}
              </span>
              <span v-if="check.error" class="text-error">{{ check.error }}</span>
              <ul v-if="check.warnings.length">
                <li v-for="(warning, i) in check.warnings" :key="i">{{ warning }}</li>
              </ul>
            </div>
          </div>

          <div v-if="videoPreviewUrl" class="card-body compact">
            <video class="video-preview" :src="videoPreviewUrl" controls preload="metadata"></video>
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
              <div class="progress"><span :style="{ width: `${aggregateProgress}%` }" /></div>
              <span>
                <Upload :size="15" />
                {{ aggregateProgress < 100
                  ? `${byteProgress} · ${aggregateProgress}%`
                  : 'Обработка на сервере…' }}
              </span>
            </div>
            <button class="button button-primary full-button" :disabled="saving" @click="submit">
              <Save :size="16" /> {{ saving ? 'Сохраняем…' : 'Сохранить материал' }}
            </button>
          </div>
        </section>
      </aside>
    </form>
    </template>
  </div>
</template>
