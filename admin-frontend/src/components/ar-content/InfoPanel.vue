<script setup lang="ts">
import { AtSign, Building2, CalendarDays, FolderKanban, Hash, Mail, Phone, User } from '@lucide/vue'

import StatusBadge from '@/components/StatusBadge.vue'
import { copyText } from '@/lib/clipboard'
import { formatDate } from '@/lib/format'
import type { ARContent } from '@/types'

defineProps<{ content: ARContent }>()
</script>

<template>
  <section class="card">
    <div class="card-header"><div><h2>Информация</h2><p>Заказчик, структура и служебные идентификаторы</p></div></div>
    <div class="card-body detail-grid info-grid">
      <div class="detail-item"><span><User :size="13" /> Заказчик</span><strong>{{ content.customer_name || 'Не указан' }}</strong></div>
      <div class="detail-item"><span><Phone :size="13" /> Телефон</span><strong>{{ content.customer_phone || '—' }}</strong></div>
      <div class="detail-item"><span><Mail :size="13" /> Email</span><strong>{{ content.customer_email || '—' }}</strong></div>
      <div class="detail-item"><span><Building2 :size="13" /> Компания</span><strong>{{ content.company_name || `#${content.company_id}` }}</strong></div>
      <div class="detail-item"><span><FolderKanban :size="13" /> Проект</span><strong>{{ content.project_name || `#${content.project_id}` }}</strong></div>
      <div class="detail-item"><span><CalendarDays :size="13" /> Срок подписки</span><strong>{{ content.duration_years }} лет</strong></div>
      <div class="detail-item"><span><CalendarDays :size="13" /> Создан</span><strong>{{ formatDate(content.created_at) }}</strong></div>
      <div class="detail-item"><span><CalendarDays :size="13" /> Обновлён</span><strong>{{ formatDate(content.updated_at) }}</strong></div>
      <div class="detail-item">
        <span><Hash :size="13" /> ID записи</span>
        <button type="button" class="inline-copy" @click="copyText(String(content.id), 'ID скопирован')">{{ content.id }}</button>
      </div>
      <div class="detail-item">
        <span><AtSign :size="13" /> Статус</span>
        <StatusBadge :status="content.status" />
      </div>
    </div>
  </section>
</template>
