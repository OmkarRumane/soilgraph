<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ title: string; values: number[] }>()

const width = 600
const height = 180
const pad = 28

const points = computed(() => {
  const low = Math.min(...props.values)
  const span = Math.max(...props.values) - low || 1
  const step = (width - pad * 2) / Math.max(props.values.length - 1, 1)
  return props.values.map((value, year) => ({
    year,
    value,
    x: pad + year * step,
    y: height - pad - ((value - low) / span) * (height - pad * 2),
  }))
})
const line = computed(() => points.value.map((p) => `${p.x},${p.y}`).join(' '))
</script>

<template>
  <figure class="card">
    <figcaption>{{ title }}</figcaption>
    <svg :viewBox="`0 0 ${width} ${height}`" role="img" :aria-label="`${title}, from ${values[0]} to ${values[values.length - 1]}`">
      <polyline :points="line" fill="none" stroke="currentColor" stroke-width="3" />
      <g v-for="point in points" :key="point.year">
        <circle :cx="point.x" :cy="point.y" r="4" fill="currentColor"><title>Year {{ point.year }}: {{ point.value }}</title></circle>
        <text v-if="values.length <= 11" :x="point.x" :y="height - 6" text-anchor="middle">{{ point.year }}</text>
      </g>
      <text :x="pad" y="14">{{ values[0] }}</text>
      <text :x="width - pad" y="14" text-anchor="end">{{ values[values.length - 1] }}</text>
    </svg>
  </figure>
</template>
