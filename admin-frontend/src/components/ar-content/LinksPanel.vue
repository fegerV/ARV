<script setup lang="ts">
import { Copy, Download, ExternalLink, Fingerprint, Link2, QrCode } from '@lucide/vue'

import { absoluteUrl, copyText } from '@/lib/clipboard'
import { onPreviewError } from '@/lib/media'
import type { ARContent } from '@/types'

const props = defineProps<{ content: ARContent }>()

const publicUrl = () => absoluteUrl(props.content.public_url || props.content.unique_link || props.content.public_link)
</script>

<template>
  <section class="card">
    <div class="card-header"><div><h2>Ссылки и QR</h2><p>Публичный сценарий и его идентификаторы</p></div></div>
    <div class="card-body links-body">
      <div class="link-row">
        <span class="link-label"><Link2 :size="15" /> Публичная ссылка</span>
        <code :title="publicUrl()">{{ publicUrl() || 'Не создана' }}</code>
        <button class="icon-button" :disabled="!publicUrl()" aria-label="Копировать" @click="copyText(publicUrl(), 'Ссылка скопирована')"><Copy :size="15" /></button>
        <a v-if="publicUrl()" class="icon-button" :href="publicUrl()" target="_blank" aria-label="Открыть"><ExternalLink :size="15" /></a>
      </div>
      <div class="link-row">
        <span class="link-label"><Link2 :size="15" /> Уникальная ссылка</span>
        <code :title="content.unique_link || ''">{{ content.unique_link || '—' }}</code>
        <button class="icon-button" :disabled="!content.unique_link" aria-label="Копировать" @click="copyText(absoluteUrl(content.unique_link), 'Ссылка скопирована')"><Copy :size="15" /></button>
      </div>
      <div class="link-row">
        <span class="link-label"><Fingerprint :size="15" /> UUID</span>
        <code>{{ content.unique_id || '—' }}</code>
        <button class="icon-button" :disabled="!content.unique_id" aria-label="Копировать" @click="copyText(content.unique_id, 'UUID скопирован')"><Copy :size="15" /></button>
      </div>

      <div class="qr-block">
        <img v-if="content.qr_code_url" :src="content.qr_code_url" alt="QR-код публичного сценария" @error="onPreviewError" />
        <div v-else class="media-empty"><QrCode :size="30" /></div>
        <span>QR-код ведёт на публичный AR-сценарий</span>
        <div class="qr-downloads">
          <a v-if="content.qr_code_url" class="button button-secondary" :href="content.qr_code_url" download><Download :size="15" /> PNG</a>
          <a class="button button-secondary" :href="`/api/ar-content/${content.id}/qr-code.svg`" download><Download :size="15" /> SVG</a>
        </div>
      </div>
    </div>
  </section>
</template>
