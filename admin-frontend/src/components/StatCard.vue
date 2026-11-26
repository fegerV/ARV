<script setup lang="ts">
import type { Component } from 'vue'

import TrendChart from '@/components/TrendChart.vue'
import { formatNumber } from '@/lib/format'
import type { TrendPoint } from '@/types'

const props = withDefaults(defineProps<{
  label: string
  value: number | string
  detail?: string
  icon: Component
  tone?: 'primary' | 'positive' | 'warning' | 'danger'
  spark?: TrendPoint[]
}>(), { detail: '', tone: 'primary', spark: () => [] })

const display = () => (typeof props.value === 'number' ? formatNumber(props.value) : props.value)
</script>

<template>
  <article class="card stat-card" :class="{ 'has-spark': spark.length }">
    <div class="stat-top">
      <span class="stat-icon" :class="`tone-${tone}`"><component :is="icon" :size="20" /></span>
      <span v-if="detail" class="stat-detail">{{ detail }}</span>
    </div>
    <strong class="stat-value">{{ display() }}</strong>
    <span class="stat-label">{{ label }}</span>
    <TrendChart v-if="spark.length" :points="spark" compact />
  </article>
</template>
