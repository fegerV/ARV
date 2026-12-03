<script setup lang="ts">
import {
  Archive, ArrowLeft, Boxes, Building2, CalendarDays, Copy, Download, ExternalLink,
  FolderKanban, Pencil, RefreshCw, Trash2,
} from '@lucide/vue'

import StatusBadge from '@/components/StatusBadge.vue'
import { copyText, absoluteUrl } from '@/lib/clipboard'
import { formatDate, formatNumber } from '@/lib/format'
import { onPreviewError } from '@/lib/media'
import type { ARContent } from '@/types'

const props = defineProps<{
  content: ARContent
  views30d: number
  busy: string | null
  editable: boolean
}>()

const emit = defineEmits<{ regenerate: []; archive: []; remove: [] }>()

const publicUrl = () => absoluteUrl(props.content.public_url || props.content.unique_link || props.content.public_link)
</script>

<template>
  <section class="card content-hero">
    <div class="hero-media">
      <img v-if="content.thumbnail_url || content.photo_url" :src="content.thumbnail_url || content.photo_url || ''" alt="Портрет-маркер" @error="onPreviewError" />
      <div v-else class="media-empty"><Boxes :size="42" /></div>
      <div class="hero-media-badges">
        <StatusBadge :status="content.marker_status === 'low_quality' ? 'low_quality' : content.status" />
        <span v-if="content.marker_url" class="hero-pill">Маркер готов</span>
      </div>
    </div>

    <div class="hero-body">
      <div class="hero-topline">
        <div class="hero-heading">
          <RouterLink class="hero-back" to="/content"><ArrowLeft :size="15" /> AR-контент</RouterLink>
          <h1>{{ content.order_number }}</h1>
          <p class="hero-customer">{{ content.customer_name || 'Заказчик не указан' }}</p>
        </div>
        <div v-if="editable" class="hero-actions">
          <RouterLink class="button button-secondary" :to="`/content/${content.id}/edit`"><Pencil :size="16" /> Изменить</RouterLink>
          <button class="button button-secondary" :disabled="busy === 'regenerate-media'" @click="emit('regenerate')">
            <RefreshCw :size="16" :class="{ spin: busy === 'regenerate-media' }" /> Пересоздать медиа
          </button>
          <button
            class="button button-secondary"
            :disabled="content.status === 'archived' || busy === 'status-archived'"
            @click="emit('archive')"
          >
            <Archive :size="16" /> В архив
          </button>
          <button class="button button-danger" :disabled="busy === 'delete-content'" @click="emit('remove')"><Trash2 :size="16" /> Удалить</button>
        </div>
      </div>

      <div class="hero-meta">
        <span><Building2 :size="15" /> {{ content.company_name || `Компания #${content.company_id}` }}</span>
        <span><FolderKanban :size="15" /> {{ content.project_name || `Проект #${content.project_id}` }}</span>
        <span><CalendarDays :size="15" /> {{ formatDate(content.created_at) }}</span>
        <button type="button" class="hero-copy" title="Скопировать номер заказа" @click="copyText(content.order_number, 'Номер заказа скопирован')">
          № <Copy :size="13" />
        </button>
        <button type="button" class="hero-copy" title="Скопировать UUID" @click="copyText(content.unique_id, 'UUID скопирован')">
          UUID <Copy :size="13" />
        </button>
      </div>

      <div class="hero-metrics">
        <div class="metric-box"><strong>{{ formatNumber(content.views_count) }}</strong><span>всего просмотров</span></div>
        <div class="metric-box"><strong>{{ formatNumber(views30d) }}</strong><span>за 30 дней</span></div>
        <div class="metric-box"><strong>{{ content.duration_years }} лет</strong><span>срок подписки</span></div>
        <div class="metric-box"><strong>{{ content.videos?.length || 0 }}</strong><span>видеоматериалов</span></div>
      </div>

      <div class="hero-links">
        <a v-if="publicUrl()" class="button button-primary" :href="publicUrl()" target="_blank"><ExternalLink :size="16" /> Открыть AR-сценарий</a>
        <button class="button button-secondary" :disabled="!publicUrl()" @click="copyText(publicUrl(), 'Публичная ссылка скопирована')"><Copy :size="16" /> Копировать ссылку</button>
        <a v-if="content.qr_code_url" class="button button-secondary" :href="content.qr_code_url" download><Download :size="16" /> QR PNG</a>
        <a class="button button-secondary" :href="`/api/ar-content/${content.id}/qr-code.svg`" download><Download :size="16" /> QR SVG</a>
        <a class="button button-ghost" :href="`/ar-content/${content.id}`" target="_blank">Старая карточка <ExternalLink :size="14" /></a>
      </div>
    </div>
  </section>
</template>
