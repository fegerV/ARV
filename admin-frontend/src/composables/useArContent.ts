import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { computed, ref, type Ref } from 'vue'

import { toast } from '@/composables/useFeedback'
import { api, upload } from '@/lib/api'
import type {
  ARContent, ContentAnalytics, MarkerValidation, PlaybackPayload, RotationResponse,
  RotationSchedule, VideoItem, VideoSchedule,
} from '@/types'

/** All data and operations for one AR-content detail page. */
export function useArContent(id: Ref<number>) {
  const queryClient = useQueryClient()
  const busy = ref<string | null>(null)
  const photoBusy = ref(false)
  const photoProgress = ref(0)

  const detailKey = computed(() => ['ar-content-detail', id.value])
  const videosKey = computed(() => ['ar-videos', id.value])
  const rotationKey = computed(() => ['ar-rotation', id.value])
  const analyticsKey = computed(() => ['ar-content-analytics', id.value])
  const markerKey = computed(() => ['ar-marker-validation', id.value])
  const calendarMonth = ref(new Date().toISOString().slice(0, 7))
  const calendarKey = computed(() => ['ar-rotation-calendar', id.value, calendarMonth.value])

  async function refresh() {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: detailKey.value }),
      queryClient.invalidateQueries({ queryKey: videosKey.value }),
      queryClient.invalidateQueries({ queryKey: rotationKey.value }),
      queryClient.invalidateQueries({ queryKey: analyticsKey.value }),
      queryClient.invalidateQueries({ queryKey: calendarKey.value }),
      queryClient.invalidateQueries({ queryKey: ['ar-content'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard'] }),
    ])
  }

  const detail = useQuery({
    queryKey: detailKey,
    queryFn: () => api<ARContent>(`/api/ar-content/${id.value}`),
  })
  const videos = useQuery({
    queryKey: videosKey,
    queryFn: () => api<VideoItem[]>(`/api/videos/ar-content/${id.value}/videos?include_schedules=true`),
  })
  const rotation = useQuery({
    queryKey: rotationKey,
    queryFn: () => api<RotationResponse>(`/api/admin-v2/ar-content/${id.value}/rotation`),
  })
  const analytics = useQuery({
    queryKey: analyticsKey,
    queryFn: () => api<ContentAnalytics>(`/api/analytics/ar-content/${id.value}`),
  })
  const marker = useQuery({
    queryKey: markerKey,
    queryFn: () => api<MarkerValidation>(`/api/ar-content/${id.value}/marker/validate`),
    enabled: false,
    retry: false,
  })
  const calendar = useQuery({
    queryKey: calendarKey,
    queryFn: () => api<{ month: string; days: Array<{ date: string; video_id: number | null; title: string | null }> }>(
      `/api/rotation/ar-content/${id.value}/calendar?month=${calendarMonth.value}`,
    ),
    enabled: computed(() => Boolean(rotation.data.value?.schedule)),
  })

  async function run<T>(key: string, message: string, operation: () => Promise<T>): Promise<T | undefined> {
    busy.value = key
    try {
      const result = await operation()
      toast.success(message)
      await refresh()
      return result
    } catch (error) {
      toast.error(error instanceof Error ? error.message : 'Операция не выполнена')
      return undefined
    } finally {
      busy.value = null
    }
  }

  const videoPath = (videoId: number) => `/api/videos/ar-content/${id.value}/videos/${videoId}`

  const actions = {
    refresh,
    validateMarker: () => { void marker.refetch() },
    setActive: (videoId: number) => run('video-active', 'Активное видео обновлено', () =>
      api(`${videoPath(videoId)}/set-active`, { method: 'PATCH' })),
    setPlayback: (payload: PlaybackPayload) => {
      if (payload.mode === 'manual' && payload.activeVideoId === null) {
        toast.error('Сначала выберите активное видео')
        return Promise.resolve(undefined)
      }
      const body = payload.mode === 'manual'
        ? { mode: payload.mode, active_video_id: payload.activeVideoId }
        : { mode: payload.mode, active_video_ids: payload.videoIds }
      return run('playback', 'Режим воспроизведения обновлён', () =>
        api(`/api/videos/ar-content/${id.value}/playback-mode`, {
          method: 'PATCH',
          body: JSON.stringify(body),
        }))
    },
    setSubscription: (videoId: number, subscription: string) => run(`subscription-${videoId}`, 'Подписка обновлена', () =>
      api(`${videoPath(videoId)}/subscription`, {
        method: 'PATCH',
        body: JSON.stringify({ subscription }),
      })),
    setVideoRotation: (videoId: number, rotationType: string) => run(`rotation-${videoId}`, 'Тип ротации видео обновлён', () =>
      api(`${videoPath(videoId)}/rotation`, {
        method: 'PATCH',
        body: JSON.stringify({ rotation_type: rotationType }),
      })),
    setVideoActive: (videoId: number, isActive: boolean) => run(`enabled-${videoId}`, 'Видео обновлено', () =>
      api(`${videoPath(videoId)}/active`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: isActive }),
      })),
    regenerateThumbnail: (videoId: number) => run(`thumb-${videoId}`, 'Превью пересоздаётся', () =>
      api(`/api/videos/${videoId}/regenerate-thumbnail`, { method: 'POST' })),
    deleteVideo: (videoId: number) => run(`delete-video-${videoId}`, 'Видео удалено', () =>
      api(`/api/videos/videos/${videoId}?force=true`, { method: 'DELETE' })),
    regenerateMedia: () => run('regenerate-media', 'Медиа пересоздаётся', () =>
      api(`/api/ar-content/${id.value}/regenerate-media`, { method: 'POST' })),
    saveRotation: (payload: Partial<RotationSchedule>) => run('save-rotation', 'Ротация сохранена', () =>
      api(`/api/rotation/ar-content/${id.value}`, {
        method: 'POST',
        body: JSON.stringify(payload),
      })),
    deleteRotation: (scheduleId: number) => run('delete-rotation', 'Расписание ротации удалено', () =>
      api(`/api/rotation/${scheduleId}`, { method: 'DELETE' })),
    createSchedule: (videoId: number, payload: { start_time: string; end_time: string; description?: string }) =>
      run(`create-schedule-${videoId}`, 'Окно показа добавлено', () =>
        api(`/api/videos/ar-content/${id.value}/videos/${videoId}/schedules`, {
          method: 'POST',
          body: JSON.stringify({ ...payload, video_id: videoId }),
        })),
    updateSchedule: (videoId: number, scheduleId: number, payload: { start_time: string; end_time: string; description?: string }) =>
      run(`update-schedule-${scheduleId}`, 'Окно показа обновлено', () =>
        api(`/api/videos/ar-content/${id.value}/videos/${videoId}/schedules/${scheduleId}`, {
          method: 'PATCH',
          body: JSON.stringify(payload),
        })),
    deleteSchedule: (videoId: number, scheduleId: number) => run(`delete-schedule-${scheduleId}`, 'Окно показа удалено', () =>
      api(`/api/videos/ar-content/${id.value}/videos/${videoId}/schedules/${scheduleId}`, { method: 'DELETE' })),
    setStatus: (status: string) => {
      const content = detail.data.value
      if (!content) return Promise.resolve(undefined)
      return run(
        `status-${status}`,
        status === 'archived' ? 'AR-контент отправлен в архив' : 'Статус обновлён',
        () => api(
          `/api/companies/${content.company_id}/projects/${content.project_id}/ar-content/${id.value}`,
          { method: 'PUT', body: JSON.stringify({ status }) },
        ),
      )
    },
    removeContent: () => run('delete-content', 'AR-контент удалён', () =>
      api(`/api/ar-content/${id.value}`, { method: 'DELETE' })),
    uploadPhoto: async (companyId: number, projectId: number, file: File) => {
      photoBusy.value = true
      photoProgress.value = 0
      try {
        const data = new FormData()
        data.append('photo', file)
        const result = await upload(
          `/api/companies/${companyId}/projects/${projectId}/ar-content/${id.value}/photo`,
          'PATCH',
          data,
          (value) => { photoProgress.value = value },
        )
        toast.success('Фото и маркер обновлены')
        await refresh()
        return result
      } catch (error) {
        toast.error(error instanceof Error ? error.message : 'Не удалось загрузить фото')
        return undefined
      } finally {
        photoBusy.value = false
        photoProgress.value = 0
      }
    },
  }

  function schedulesKey(videoId: number) {
    return ['ar-video-schedules', id.value, videoId]
  }

  async function loadSchedules(videoId: number): Promise<VideoSchedule[]> {
    return api<VideoSchedule[]>(`/api/videos/ar-content/${id.value}/videos/${videoId}/schedules`)
  }

  return {
    busy, photoBusy, photoProgress, detail, videos, rotation, analytics, marker,
    calendar, calendarMonth, actions, schedulesKey, loadSchedules, refresh,
  }
}
