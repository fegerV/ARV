<script setup lang="ts">
import {
  BarChart3, Boxes, CirclePlay, Film, Info, RefreshCw, RotateCw,
} from '@lucide/vue'
import { computed, ref, type Component } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import DetailHero from '@/components/ar-content/DetailHero.vue'
import InfoPanel from '@/components/ar-content/InfoPanel.vue'
import LinksPanel from '@/components/ar-content/LinksPanel.vue'
import MarkerPanel from '@/components/ar-content/MarkerPanel.vue'
import RotationPanel from '@/components/ar-content/RotationPanel.vue'
import VideoPanel from '@/components/ar-content/VideoPanel.vue'
import PageState from '@/components/PageState.vue'
import { confirm, toast } from '@/composables/useFeedback'
import { useArContent } from '@/composables/useArContent'
import { useSessionStore } from '@/stores/session'
import type { RotationSchedule } from '@/types'

type Tab = 'overview' | 'videos' | 'rotation'
const tabs: Array<{ key: Tab; label: string; icon: Component }> = [
  { key: 'overview', label: 'Обзор', icon: Info },
  { key: 'videos', label: 'Видео', icon: Film },
  { key: 'rotation', label: 'Ротация', icon: RotateCw },
]

const route = useRoute()
const router = useRouter()
const session = useSessionStore()
const id = computed(() => Number(route.params.id))
const model = useArContent(id)
const activeTab = ref<Tab>('overview')

const content = computed(() => model.detail.data.value)
const videos = computed(() => model.videos.data.value || [])
const activeVideoId = computed(() =>
  content.value?.active_video_id
  ?? content.value?.active_video?.id
  ?? videos.value.find((item) => item.is_active)?.id
  ?? null,
)
const analytics = computed(() => model.analytics.data.value?.views_30_days || 0)
const loading = computed(() => model.detail.isLoading.value || model.videos.isLoading.value)
const canManage = computed(() => session.hasPermission('content.manage'))

async function removeContent() {
  if (!content.value) return
  const accepted = await confirm({
    title: 'Удалить AR-контент?',
    message: `«${content.value.order_number}» будет удалён вместе с медиафайлами. Это действие нельзя отменить.`,
    confirmLabel: 'Удалить материал',
  })
  if (!accepted) return
  const result = await model.actions.removeContent()
  if (result !== undefined) await router.replace('/content')
}

async function archiveContent() {
  if (!content.value || content.value.status === 'archived') return
  const accepted = await confirm({
    title: 'Отправить в архив?',
    message: `«${content.value.order_number}» станет архивным. QR-код и публичная ссылка сохранятся.`,
    confirmLabel: 'В архив',
  })
  if (accepted) await model.actions.setStatus('archived')
}

async function removeVideo(videoId: number) {
  const video = videos.value.find((item) => item.id === videoId)
  if (!video) return
  const accepted = await confirm({
    title: 'Удалить видео?',
    message: `«${video.title || `Видео #${video.id}`}» будет удалено из этого материала.`,
    confirmLabel: 'Удалить видео',
  })
  if (accepted) await model.actions.deleteVideo(videoId)
}

async function removeRotation(scheduleId: number) {
  const accepted = await confirm({
    title: 'Удалить расписание ротации?',
    message: 'Будет использовано активное видео. Текущие правила ротации потеряются.',
    confirmLabel: 'Удалить расписание',
  })
  if (accepted) await model.actions.deleteRotation(scheduleId)
}

async function uploaded() {
  toast.success('Видео загружено')
  await model.actions.refresh()
}

async function uploadPhoto(file: File) {
  if (!content.value) return
  await model.actions.uploadPhoto(content.value.company_id, content.value.project_id, file)
}

async function saveRotation(payload: Record<string, unknown>) {
  await model.actions.saveRotation(payload as Partial<RotationSchedule>)
}
</script>

<template>
  <div>
    <PageState
      v-if="model.detail.isError.value"
      :error="model.detail.error.value?.message"
      @retry="model.detail.refetch()"
    />

    <template v-else-if="content">
      <DetailHero
        :content="content"
        :views30d="analytics"
        :busy="model.busy.value"
        :editable="canManage"
        @regenerate="model.actions.regenerateMedia()"
        @archive="archiveContent"
        @remove="removeContent"
      />

      <div class="detail-tabs" role="tablist">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          class="detail-tab"
          :class="{ active: activeTab === tab.key }"
          @click="activeTab = tab.key"
        >
          <component :is="tab.icon" :size="16" />
          {{ tab.label }}
          <span v-if="tab.key === 'videos' && videos.length" class="tab-count">{{ videos.length }}</span>
          <span v-if="tab.key === 'rotation' && model.rotation.data.value?.schedule" class="detail-tab-dot" />
        </button>
        <button class="button button-ghost detail-refresh" :disabled="model.busy.value !== null" @click="model.actions.refresh()">
          <RefreshCw :size="15" :class="{ spin: model.busy.value !== null }" /> Обновить
        </button>
      </div>

      <div v-if="activeTab === 'overview'" class="detail-stack">
        <div class="detail-columns">
          <div class="detail-stack">
            <MarkerPanel
              :content="content"
              :validation="model.marker.data.value"
              :validating="model.marker.isFetching.value"
              :busy="model.busy.value !== null"
              :photo-busy="model.photoBusy.value"
              :photo-progress="model.photoProgress.value"
              :editable="canManage"
              @validate="model.actions.validateMarker()"
              @regenerate="model.actions.regenerateMedia()"
              @photo="uploadPhoto"
            />
            <section class="card">
              <div class="card-header"><div><h2><BarChart3 :size="16" /> Активность</h2><p>Просмотры и охват материала</p></div></div>
              <div class="card-body activity-body">
                <div class="metric-box"><strong>{{ content.views_count.toLocaleString('ru-RU') }}</strong><span>всего просмотров</span></div>
                <div class="metric-box"><strong>{{ analytics.toLocaleString('ru-RU') }}</strong><span>за последние 30 дней</span></div>
                <div class="metric-box"><strong>{{ content.videos?.length || videos.length }}</strong><span>видеоматериалов</span></div>
              </div>
            </section>
          </div>
          <div class="detail-stack">
            <LinksPanel :content="content" />
            <InfoPanel :content="content" />
          </div>
        </div>
      </div>

      <VideoPanel
        v-else-if="activeTab === 'videos'"
        :content-id="content.id"
        :videos="videos"
        :active-video-id="activeVideoId"
        :busy="model.busy.value"
        :loading="model.videos.isLoading.value"
        :editable="canManage"
        @uploaded="uploaded"
        @playback="model.actions.setPlayback($event)"
        @active="model.actions.setActive($event)"
        @rotation="model.actions.setVideoRotation($event.id, $event.type)"
        @subscription="model.actions.setSubscription($event.id, $event.value)"
        @enabled="model.actions.setVideoActive($event.id, $event.value)"
        @thumbnail="model.actions.regenerateThumbnail($event)"
        @remove="removeVideo($event)"
        @create-schedule="model.actions.createSchedule($event.id, $event.data)"
        @update-schedule="model.actions.updateSchedule($event.id, $event.scheduleId, $event.data)"
        @delete-schedule="model.actions.deleteSchedule($event.id, $event.scheduleId)"
      />

      <div v-else class="detail-stack">
        <RotationPanel
          :content-id="id"
          :rotation="model.rotation.data.value"
          :videos="videos"
          :calendar="model.calendar.data.value"
          :month="model.calendarMonth.value"
          :busy="model.busy.value"
          :editable="canManage"
          @save="saveRotation"
          @delete="removeRotation"
          @month="model.calendarMonth.value = $event"
        />
        <div class="legacy-note">
          <CirclePlay :size="17" />
          <span>Для ручной загрузки больших видео и тонкой настройки плеера можно открыть старую карточку.</span>
          <a :href="`/ar-content/${content.id}`" target="_blank">Открыть</a>
        </div>
      </div>
    </template>

    <PageState v-else-if="loading" loading />
    <PageState v-else empty empty-title="Материал не найден" empty-text="Возможно, он был удалён или у вас нет доступа.">
      <RouterLink class="button button-primary" to="/content"><Boxes :size="16" /> К списку контента</RouterLink>
    </PageState>
  </div>
</template>
