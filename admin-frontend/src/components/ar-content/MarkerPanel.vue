<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Image, RefreshCw, ShieldCheck, Upload } from '@lucide/vue'

import StatusBadge from '@/components/StatusBadge.vue'
import { onPreviewError } from '@/lib/media'
import type { ARContent, MarkerValidation } from '@/types'

defineProps<{
  content: ARContent
  validation?: MarkerValidation
  validating: boolean
  busy: boolean
  photoBusy: boolean
  photoProgress: number
  editable: boolean
}>()

const emit = defineEmits<{ validate: []; regenerate: []; photo: [file: File] }>()

function onPhotoChange(event: Event) {
  const file = (event.target as HTMLInputElement).files?.[0]
  if (file) emit('photo', file)
}
</script>

<template>
  <section class="card">
    <div class="card-header">
      <div><h2>AR-маркер и фото</h2><p>Фото заказчика, качество распознавания и быстрая замена изображения</p></div>
      <div class="marker-actions">
        <label v-if="editable" class="button button-secondary upload-button" :class="{ disabled: photoBusy || busy }">
          <Upload :size="16" /> {{ photoBusy ? `Загрузка ${photoProgress}%` : 'Заменить фото' }}
          <input type="file" accept="image/*" :disabled="photoBusy || busy" @change="onPhotoChange" />
        </label>
        <button class="button button-secondary" :disabled="validating" @click="emit('validate')">
          <ShieldCheck :size="16" :class="{ spin: validating }" /> {{ validating ? 'Проверяем…' : 'Проверить' }}
        </button>
      </div>
    </div>

    <div class="card-body marker-layout">
      <div v-if="photoBusy" class="progress marker-progress"><span :style="{ width: `${photoProgress}%` }" /></div>
      <div class="marker-preview">
        <img v-if="content.marker_url || content.photo_url" :src="content.marker_url || content.photo_url || ''" alt="AR-маркер" @error="onPreviewError" />
        <div v-else class="media-empty"><Image :size="34" /></div>
      </div>

      <div class="marker-info">
        <div class="marker-status-row">
          <StatusBadge :status="content.marker_status || 'unknown'" />
          <span v-if="validation?.validation.is_valid" class="success-text"><CheckCircle2 :size="14" /> Маркер пригоден для ARCore</span>
          <span v-else-if="validation" class="marker-warning"><AlertTriangle :size="14" /> Есть замечания</span>
        </div>

        <template v-if="validation">
          <div class="detail-grid marker-facts">
            <div class="detail-item"><span>Разрешение</span><strong>{{ validation.validation.width || '—' }} × {{ validation.validation.height || '—' }}</strong></div>
            <div class="detail-item"><span>Качество</span><strong>{{ validation.validation.quality_assessment }}</strong></div>
            <div class="detail-item"><span>Пикселей</span><strong>{{ validation.validation.image_size?.toLocaleString('ru-RU') || '—' }}</strong></div>
            <div class="detail-item"><span>Источник</span><strong>{{ validation.status }}</strong></div>
          </div>
          <ul class="marker-advice">
            <li v-for="(item, index) in validation.recommendations" :key="index">{{ item }}</li>
          </ul>
        </template>
        <p v-else class="form-hint">Запустите проверку, чтобы увидеть разрешение и рекомендации по качеству распознавания.</p>

        <button v-if="editable" class="button button-secondary" :disabled="busy" @click="emit('regenerate')">
          <RefreshCw :size="16" /> Пересоздать превью и маркер
        </button>
      </div>
    </div>
  </section>
</template>
