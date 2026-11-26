<script setup lang="ts">
import { AlertTriangle, Inbox, LoaderCircle, RefreshCw } from '@lucide/vue'

defineProps<{ loading?: boolean; error?: string | null; empty?: boolean; emptyTitle?: string; emptyText?: string }>()
defineEmits<{ retry: [] }>()
</script>

<template>
  <div v-if="loading" class="page-state"><LoaderCircle class="spin" :size="28" /><strong>Загружаем данные</strong><span>Это займёт несколько секунд</span></div>
  <div v-else-if="error" class="page-state state-error"><AlertTriangle :size="28" /><strong>Не удалось загрузить данные</strong><span>{{ error }}</span><button class="button button-secondary" @click="$emit('retry')"><RefreshCw :size="16" /> Повторить</button></div>
  <div v-else-if="empty" class="page-state"><Inbox :size="30" /><strong>{{ emptyTitle || 'Пока ничего нет' }}</strong><span>{{ emptyText || 'Здесь появятся данные после создания первой записи.' }}</span><slot /></div>
</template>
