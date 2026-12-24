<script setup lang="ts">
import type { PlanSummary } from '../api'
import { statusLabel, statusTone, when } from '../format'

defineProps<{ plans: PlanSummary[] }>()
</script>

<template>
  <ul class="plan-list">
    <li v-for="plan in plans" :key="plan.thread_id">
      <RouterLink :to="`/plans/${plan.thread_id}`" class="card row">
        <span>
          <strong>{{ plan.goal }}</strong>
          <small class="muted">{{ when(plan.updated_at) }}</small>
        </span>
        <span class="badge" :class="statusTone(plan.status, plan.paused_for_human_review)">
          {{ statusLabel(plan.status, plan.paused_for_human_review) }}
        </span>
      </RouterLink>
    </li>
  </ul>
</template>
