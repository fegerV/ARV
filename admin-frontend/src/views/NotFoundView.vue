<script setup lang="ts">
import { Home } from '@lucide/vue'
</script>

<template><div class="page-state not-found"><strong>Страница не найдена</strong><span>Возможно, адрес изменился при переходе на новую версию админки.</span><RouterLink class="button button-primary" to="/"><Home :size="16" /> На главную</RouterLink></div></template>
