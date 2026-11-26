<script setup lang="ts">
import { computed, ref, useId } from 'vue'

import type { TrendPoint } from '@/types'

const props = withDefaults(defineProps<{ points: TrendPoint[]; compact?: boolean }>(), {
  compact: false,
})

const WIDTH = 600
const HEIGHT = 160
const PADDING = 8
const gradientId = useId()
const active = ref<number | null>(null)

const maximum = computed(() => Math.max(1, ...props.points.map((point) => point.views)))
const coords = computed(() =>
  props.points.map((point, index) => ({
    x: props.points.length <= 1 ? WIDTH / 2 : PADDING + (index * (WIDTH - PADDING * 2)) / (props.points.length - 1),
    y: HEIGHT - PADDING - (point.views / maximum.value) * (HEIGHT - PADDING * 2 - 10),
    point,
  })),
)
const line = computed(() => coords.value.map((item, index) => `${index ? 'L' : 'M'} ${item.x.toFixed(1)} ${item.y.toFixed(1)}`).join(' '))
const area = computed(() => {
  if (!coords.value.length) return ''
  const first = coords.value[0]
  const last = coords.value[coords.value.length - 1]
  return `${line.value} L ${last.x.toFixed(1)} ${HEIGHT} L ${first.x.toFixed(1)} ${HEIGHT} Z`
})
const selected = computed(() => (active.value === null ? null : coords.value[active.value] || null))
const axisPoints = computed(() => {
  if (props.compact || props.points.length <= 8) return props.points
  const step = Math.ceil((props.points.length - 1) / 7)
  const sampled = props.points.filter((_, index) => index % step === 0).slice(0, 8)
  const last = props.points[props.points.length - 1]
  if (sampled[sampled.length - 1]?.day !== last.day) sampled.push(last)
  return sampled
})

function move(event: MouseEvent) {
  if (!props.points.length) return
  const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
  const ratio = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width))
  active.value = Math.round(ratio * (props.points.length - 1))
}

function shortDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString('ru-RU', { day: '2-digit', month: 'short' })
}
</script>

<template>
  <div v-if="points.length" class="trend-chart" :class="{ compact }" @mousemove="move" @mouseleave="active = null">
    <svg :viewBox="`0 0 ${WIDTH} ${HEIGHT}`" preserveAspectRatio="none" role="img" aria-label="Динамика просмотров">
      <defs>
        <linearGradient :id="gradientId" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="var(--primary)" stop-opacity=".3" />
          <stop offset="100%" stop-color="var(--primary)" stop-opacity="0" />
        </linearGradient>
      </defs>
      <path :d="area" :fill="`url(#${gradientId})`" />
      <path class="trend-line" :d="line" vector-effect="non-scaling-stroke" />
      <circle v-if="coords.length === 1" class="trend-point" :cx="coords[0].x" :cy="coords[0].y" r="5" vector-effect="non-scaling-stroke" />
      <circle v-else-if="selected" class="trend-point" :cx="selected.x" :cy="selected.y" r="5" vector-effect="non-scaling-stroke" />
    </svg>
    <div
      v-if="selected && !compact"
      class="trend-tooltip"
      :style="{ left: `${(selected.x / WIDTH) * 100}%`, top: `${(selected.y / HEIGHT) * 100}%` }"
    >
      {{ shortDate(selected.point.day) }} · {{ selected.point.views }} просмотров
    </div>
    <div v-if="!compact" class="trend-axis">
      <span v-for="point in axisPoints" :key="point.day">{{ shortDate(point.day) }}</span>
    </div>
  </div>
  <div v-else class="chart-empty">Нет данных за выбранный период</div>
</template>
