<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { getPlan, resumePlan, type Plan, type Result } from '../api'
import LineChart from '../components/LineChart.vue'
import { label, statusLabel, statusTone } from '../format'

const props = defineProps<{ id: string }>()

const plan = ref<Plan | null>(null)
const error = ref('')
const busy = ref(false)
const tab = ref('Plan')
const tabs = ['Plan', 'Forecast', 'Carbon', 'Sources']
const pending = ref<boolean | null>(null)

const find = (test: (result: Result) => boolean) => computed(() => Object.values(plan.value?.results ?? {}).find(test))
const assessment = find((r) => r.soc_stock_t_c_ha !== undefined)
const selection = find((r) => r.practice !== undefined)
const chemistry = find((r) => r.soc_trajectory_t_c_ha !== undefined)
const carbon = find((r) => r.checks !== undefined)
const passages = computed(() => selection.value?.evidence?.flatMap((e) => e.passages) ?? [])

async function run(action: () => Promise<Plan>) {
  busy.value = true
  error.value = ''
  try {
    plan.value = await action()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    busy.value = false
  }
}

function confirm() {
  const approved = pending.value === true
  pending.value = null
  run(() => resumePlan(props.id, approved))
}

const print = () => window.print()

onMounted(() => run(() => getPlan(props.id)))
</script>

<template>
  <RouterLink to="/plans">Back to my plans</RouterLink>
  <p v-if="error" class="error" role="alert">{{ error }}</p>
  <p v-if="busy && !plan" role="status">Loading...</p>
  <article v-if="plan">
    <div class="row">
      <h1>Your plan <span class="badge" :class="statusTone(plan.status, plan.paused_for_human_review)">{{ statusLabel(plan.status, plan.paused_for_human_review) }}</span></h1>
      <button type="button" class="secondary" @click="print">Print</button>
    </div>

    <div v-if="plan.paused_for_human_review" class="notice">
      <p v-if="plan.can_approve"><strong>Waiting for your decision.</strong> Check the plan and the carbon result, then approve or reject it.</p>
      <p v-else><strong>We could not complete this plan.</strong> The available documents did not support a suitable practice. You can reject it and try again with different details.</p>
      <template v-if="pending === null">
        <button v-if="plan.can_approve" type="button" :disabled="busy" @click="pending = true">Approve</button>
        <button type="button" class="danger" :disabled="busy" @click="pending = false">Reject</button>
      </template>
      <template v-else>
        <p>{{ pending ? 'Approve this plan?' : 'Reject this plan?' }} This cannot be changed afterwards.</p>
        <button type="button" :class="{ danger: !pending }" :disabled="busy" @click="confirm">Yes, {{ pending ? 'approve' : 'reject' }}</button>
        <button type="button" class="secondary" @click="pending = null">Cancel</button>
      </template>
    </div>
    <p v-else-if="plan.escalation_reason" class="notice">{{ plan.escalation_reason }}</p>

    <div class="tabs" role="tablist">
      <button v-for="name in tabs" :key="name" type="button" role="tab" :aria-selected="tab === name" @click="tab = name">{{ name }}</button>
    </div>

    <section v-show="tab === 'Plan'">
      <div v-if="assessment" class="stats">
        <div class="card"><small>Soil carbon stock</small><strong>{{ assessment.soc_stock_t_c_ha }} t C/ha</strong></div>
        <div v-if="assessment.lime_t_ha_to_6_5 !== undefined" class="card"><small>Lime to reach pH 6.5</small><strong>{{ assessment.lime_t_ha_to_6_5 }} t/ha</strong></div>
      </div>
      <h2>What to do, year by year</h2>
      <p v-if="!selection?.practice">No practice could be chosen from the available sources.</p>
      <ol v-else class="timeline">
        <li v-for="step in selection.schedule ?? []" :key="step.practice" class="card">
          <small>Year {{ step.start_year }}</small>
          <strong>Start {{ step.practice.toLowerCase() }}</strong>
          <span class="muted">Sources: {{ step.citations.join('; ') || 'none' }}</span>
        </li>
      </ol>
      <p v-if="selection?.explanation" class="explanation">{{ selection.explanation }}</p>
      <p v-if="plan.excluded_practices.length" class="muted">Ruled out for this farm: {{ plan.excluded_practices.join(', ') }}</p>
    </section>

    <section v-show="tab === 'Forecast'">
      <template v-if="chemistry?.soc_trajectory_t_c_ha">
        <LineChart title="Soil carbon by year (t C/ha)" :values="chemistry.soc_trajectory_t_c_ha" />
        <LineChart v-if="chemistry.ph_trajectory" title="Soil pH by year" :values="chemistry.ph_trajectory" />
        <h2>Assumptions behind the forecast</h2>
        <ul><li v-for="item in chemistry.assumptions" :key="item">{{ item }}</li></ul>
      </template>
      <p v-else class="muted">No forecast is available for this plan.</p>
    </section>

    <section v-show="tab === 'Carbon'">
      <template v-if="carbon">
        <h2>Carbon credits <span class="badge" :class="statusTone(carbon.status ?? '', false)">{{ label(carbon.status ?? '') }}</span></h2>
        <div class="stats">
          <div class="card"><small>Per year</small><strong>{{ carbon.net_tco2e_per_year }} tCO2e</strong></div>
          <div class="card"><small>Over the plan</small><strong>{{ carbon.total_net_credits }} tCO2e</strong></div>
        </div>
        <ul class="checks">
          <li v-for="check in carbon.checks" :key="check.rule" :class="check.passed ? 'pass' : 'fail'">
            <strong>{{ check.passed ? 'Met' : 'Not met' }}: {{ label(check.rule) }}</strong>
            <small>{{ check.detail }}</small>
            <details v-if="check.references?.length">
              <summary>Related methodology passages</summary>
              <blockquote v-for="passage in check.references" :key="passage.chunk_id">
                {{ passage.text }}<cite>{{ passage.source }}</cite>
              </blockquote>
            </details>
          </li>
        </ul>
        <p class="muted">{{ carbon.methodology }}</p>
      </template>
      <p v-else class="muted">The carbon check has not run for this plan.</p>
    </section>

    <section v-show="tab === 'Sources'">
      <h2>Facts used</h2>
      <ul v-if="selection?.paths?.length"><li v-for="(path, i) in selection.paths" :key="i">{{ path }}</li></ul>
      <p v-else class="muted">No facts were recorded.</p>
      <h2>Passages from documents</h2>
      <blockquote v-for="passage in passages" :key="passage.chunk_id" class="card">
        {{ passage.text }}<cite>{{ passage.source }}</cite>
      </blockquote>
      <p v-if="!passages.length" class="muted">No passages were recorded.</p>
    </section>
    <p class="muted">Plan ID: {{ plan.thread_id }}</p>
  </article>
</template>
