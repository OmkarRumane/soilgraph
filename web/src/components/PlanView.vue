<script setup lang="ts">
import { computed } from 'vue'
import type { Plan, Result } from '../api'

const props = defineProps<{ plan: Plan; busy: boolean }>()
defineEmits<{ decide: [approved: boolean] }>()

const find = (test: (result: Result) => boolean) => computed(() => Object.values(props.plan.results).find(test))

const assessment = find((r) => r.soc_stock_t_c_ha !== undefined)
const selection = find((r) => r.practice !== undefined)
const chemistry = find((r) => r.soc_trajectory_t_c_ha !== undefined)
const carbon = find((r) => r.checks !== undefined)

const passages = computed(() => selection.value?.evidence?.flatMap((e) => e.passages) ?? [])
const label = (value: string) => value.replace(/_/g, ' ')
</script>

<template>
  <article>
    <h2>Plan <span class="badge">{{ label(plan.status) }}</span></h2>
    <p class="muted">ID: {{ plan.thread_id }}</p>

    <div v-if="plan.paused_for_human_review" class="notice">
      <p><strong>Waiting for your decision.</strong> {{ plan.escalation_reason }}</p>
      <button type="button" :disabled="busy" @click="$emit('decide', true)">Approve</button>
      <button type="button" class="danger" :disabled="busy" @click="$emit('decide', false)">Reject</button>
    </div>
    <p v-else-if="plan.escalation_reason" class="notice">{{ plan.escalation_reason }}</p>

    <template v-if="assessment">
      <h3>Current soil</h3>
      <p>Carbon stock: {{ assessment.soc_stock_t_c_ha }} t C/ha
        <template v-if="assessment.lime_t_ha_to_6_5"> - lime to reach pH 6.5: {{ assessment.lime_t_ha_to_6_5 }} t/ha</template>
      </p>
    </template>

    <template v-if="selection">
      <h3>Practices by year</h3>
      <p v-if="!selection.practice">No practice could be selected from the evidence.</p>
      <ol v-else class="schedule">
        <li v-for="step in selection.schedule ?? []" :key="step.practice">
          <strong>Year {{ step.start_year }}: {{ step.practice }}</strong>
          <span class="muted">support score {{ step.score }}</span>
          <small>{{ step.citations.join('; ') }}</small>
        </li>
      </ol>
      <p v-if="selection.explanation" class="explanation">{{ selection.explanation }}</p>
      <p v-if="plan.excluded_practices.length" class="muted">Ruled out: {{ plan.excluded_practices.join(', ') }}</p>
      <details v-if="selection.paths?.length">
        <summary>Graph facts used</summary>
        <ul><li v-for="(path, i) in selection.paths" :key="i">{{ path }}</li></ul>
      </details>
      <details v-if="passages.length">
        <summary>Source passages</summary>
        <blockquote v-for="passage in passages" :key="passage.chunk_id">
          {{ passage.text }}<cite>{{ passage.source }}</cite>
        </blockquote>
      </details>
    </template>

    <template v-if="chemistry">
      <h3>Forecast</h3>
      <table>
        <thead>
          <tr><th>Year</th><th>Soil carbon (t C/ha)</th><th v-if="chemistry.ph_trajectory">pH</th></tr>
        </thead>
        <tbody>
          <tr v-for="(stock, year) in chemistry.soc_trajectory_t_c_ha" :key="year">
            <td>{{ year }}</td><td>{{ stock }}</td><td v-if="chemistry.ph_trajectory">{{ chemistry.ph_trajectory[year] }}</td>
          </tr>
        </tbody>
      </table>
      <details>
        <summary>Assumptions</summary>
        <ul><li v-for="item in chemistry.assumptions" :key="item">{{ item }}</li></ul>
      </details>
    </template>

    <template v-if="carbon">
      <h3>Carbon eligibility <span class="badge">{{ label(carbon.status ?? '') }}</span></h3>
      <p>{{ carbon.net_tco2e_per_year }} tCO2e per year, {{ carbon.total_net_credits }} over the plan.</p>
      <p class="muted">{{ carbon.methodology }}</p>
      <ul class="checks">
        <li v-for="check in carbon.checks" :key="check.rule" :class="check.passed ? 'pass' : 'fail'">
          <strong>{{ check.passed ? 'Pass' : 'Fail' }}: {{ label(check.rule) }}</strong>
          <small>{{ check.detail }}</small>
        </li>
      </ul>
    </template>
  </article>
</template>
