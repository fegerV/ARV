<script setup lang="ts">
import { RefreshCw, ServerOff } from '@lucide/vue'

import { useSessionStore } from '@/stores/session'

const session = useSessionStore()
</script>

<template>
  <div class="startup-error-page">
    <div class="card startup-error-card">
      <ServerOff :size="36" />
      <p class="eyebrow">Admin v2 недоступна</p>
      <h1>Не удалось открыть панель</h1>
      <p>{{ session.error || 'Сервер временно не отвечает. Проверьте соединение и повторите попытку.' }}</p>
      <div class="page-actions">
        <button class="button button-primary" @click="session.retry()"><RefreshCw :size="16" /> Повторить</button>
        <a class="button button-secondary" href="/admin">Открыть старую админку</a>
      </div>
    </div>
  </div>
</template>
