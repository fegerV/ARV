<script setup lang="ts">
import { Film, RefreshCw, Upload } from '@lucide/vue'
import { computed, ref } from 'vue'

import VideoRow from '@/components/ar-content/VideoRow.vue'
import PageState from '@/components/PageState.vue'
import { upload } from '@/lib/api'
import type { PlaybackPayload, VideoItem } from '@/types'

type SchedulePayload = { start_time: string; end_time: string; description?: string }

const props = defineProps<{
  contentId: number
  videos: VideoItem[]
  activeVideoId: number | null
  busy: string | null
  loading: boolean
  editable: boolean
}>()
const emit = defineEmits<{
  uploaded: []
  playback: [payload: PlaybackPayload]
  active: [id: number]
  rotation: [payload: { id: number; type: string }]
  subscription: [payload: { id: number; value: string }]
  enabled: [payload: { id: number; value: boolean }]
  thumbnail: [id: number]
  remove: [id: number]
  'create-schedule': [payload: { id: number; data: SchedulePayload }]
  'update-schedule': [payload: { id: number; scheduleId: number; data: SchedulePayload }]
  'delete-schedule': [payload: { id: number; scheduleId: number }]
}>()

const uploading = ref(false)
const progress = ref(0)
const error = ref('')

const playbackMode = computed<'manual' | 'sequential' | 'cyclic'>(() => {
  const rotating = props.videos.find((item) => item.rotation_type === 'sequential' || item.rotation_type === 'cyclic')
  if (!rotating) return 'manual'
  return rotating.rotation_type === 'sequential' ? 'sequential' : 'cyclic'
})

function changePlayback(event: Event) {
  const mode = (event.target as HTMLSelectElement).value as PlaybackPayload['mode']
  emit('playback', {
    mode,
    activeVideoId: props.activeVideoId
      ?? props.videos.find((item) => item.is_active)?.id
      ?? props.videos[0]?.id
      ?? null,
    videoIds: props.videos.filter((item) => item.is_active).map((item) => item.id),
  })
}

async function onFiles(event: Event) {
  const files = Array.from((event.target as HTMLInputElement).files || [])
  if (!files.length) return
  const data = new FormData()
  files.forEach((file) => data.append('videos', file))
  uploading.value = true
  progress.value = 0
  error.value = ''
  try {
    await upload(`/api/videos/ar-content/${props.contentId}/videos`, 'POST', data, (value) => { progress.value = value })
    emit('uploaded')
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : 'Не удалось загрузить видео'
  } finally {
    uploading.value = false
    ;(event.target as HTMLInputElement).value = ''
  }
}
</script>

<template>
  <section class="card video-panel">
    <div class="card-header">
      <div><h2>Видеоматериалы</h2><p>Активное видео, подписки, окна показа и порядок ротации</p></div>
      <label v-if="editable" class="button button-primary upload-button">
        <Upload :size="16" /> {{ uploading ? `Загрузка ${progress}%` : 'Загрузить видео' }}
        <input type="file" accept="video/mp4,video/webm,video/quicktime" multiple @change="onFiles" />
      </label>
    </div>

    <div v-if="videos.length" class="playback-bar">
      <span class="playback-label"><Film :size="16" /> Режим воспроизведения</span>
      <select class="field" :value="playbackMode" :disabled="busy !== null || !editable" @change="changePlayback">
        <option value="manual">Ручной — активное видео</option>
        <option value="sequential">Последовательный</option>
        <option value="cyclic">Циклический</option>
      </select>
      <button class="button button-ghost" :disabled="busy !== null" @click="emit('uploaded')"><RefreshCw :size="15" /> Обновить список</button>
    </div>

    <PageState v-if="loading" loading />
    <PageState v-else-if="!videos.length" empty empty-title="Видео не загружено" empty-text="Загрузите MP4, WebM или MOV — после обработки видео появятся здесь." />
    <div v-else class="video-list">
      <VideoRow
        v-for="video in videos"
        :key="video.id"
        :video="video"
        :active-video-id="activeVideoId"
        :busy="busy"
        :editable="editable"
        @active="emit('active', $event)"
        @rotation="emit('rotation', $event)"
        @subscription="emit('subscription', $event)"
        @enabled="emit('enabled', $event)"
        @thumbnail="emit('thumbnail', $event)"
        @remove="emit('remove', $event)"
        @create-schedule="emit('create-schedule', $event)"
        @update-schedule="emit('update-schedule', $event)"
        @delete-schedule="emit('delete-schedule', $event)"
      />
    </div>

    <div v-if="error" class="card-body compact"><p class="alert alert-error">{{ error }}</p></div>
    <div v-if="uploading" class="card-body compact"><div class="progress"><span :style="{ width: `${progress}%` }" /></div></div>
  </section>
</template>
