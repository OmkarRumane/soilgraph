<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { creation, draft, emptyDraft, startPlan } from '../store'

const router = useRouter()
const step = ref(1)
const titles = ['Farm and goal', 'Soil test', 'Review']
const documents = ['baseline soil samples', 'land tenure proof', 'management records']

watch(
  () => creation.planId,
  (id) => {
    if (!id) return
    creation.planId = ''
    Object.assign(draft, emptyDraft())
    router.push(`/plans/${id}`)
  },
  { immediate: true },
)

const summary = computed(() => [
  ['Goal', draft.goal],
  ['Region', draft.region || 'Not given'],
  ['Climate', draft.climate || 'Not given'],
  ['Area', `${draft.area_ha} ha`],
  ['Soil organic carbon', `${draft.soc_percent}%`],
  ['Bulk density', `${draft.bulk_density} g/cm3`],
  ['Soil pH', draft.ph === '' ? 'Not given' : String(draft.ph)],
  ['Plan length', `${draft.horizon_years} years`],
])

function useExample() {
  Object.assign(draft, {
    goal: 'Restore soil organic carbon with cover crops',
    climate: 'semi-arid',
    soc_percent: 1.1,
    bulk_density: 1.3,
    ph: 6.2,
    area_ha: 12,
  })
}

function next() {
  if (step.value < 3) {
    step.value++
    return
  }
  startPlan({
    goal: draft.goal,
    horizon_years: Number(draft.horizon_years),
    require_human_for_carbon: draft.require_human_for_carbon,
    farm_profile: {
      region: draft.region || undefined,
      climate: draft.climate || undefined,
      soc_percent: Number(draft.soc_percent),
      bulk_density: Number(draft.bulk_density),
      ph: draft.ph === '' ? undefined : draft.ph,
      area_ha: Number(draft.area_ha),
      evidence: [...draft.evidence],
    },
  })
}
</script>

<template>
  <h1>New plan</h1>
  <section v-if="creation.busy" class="card progress" role="status">
    <div class="spinner" aria-hidden="true"></div>
    <h2>Preparing your plan... {{ creation.seconds }}s</h2>
    <p class="muted">Searching sources, choosing practices and running the calculations. This can take a few minutes. You can look around the app, but do not close or reload this page.</p>
  </section>
  <template v-else>
    <ol class="stepper">
      <li v-for="(title, i) in titles" :key="title" :class="{ active: step === i + 1, done: step > i + 1 }">{{ i + 1 }}. {{ title }}</li>
    </ol>
    <p v-if="creation.error" class="error" role="alert">{{ creation.error }}</p>
    <form class="card" @submit.prevent="next">
      <template v-if="step === 1">
        <button type="button" class="link" @click="useExample">Fill with example values</button>
        <label>What do you want to achieve?
          <textarea v-model="draft.goal" required minlength="5" rows="2" placeholder="e.g. Restore soil organic carbon with cover crops" />
        </label>
        <div class="grid">
          <label>Region (optional)<input v-model="draft.region" placeholder="e.g. Deccan plateau" /></label>
          <label>Climate (optional)<input v-model="draft.climate" placeholder="e.g. semi-arid" /></label>
          <label>Area in hectares<input v-model.number="draft.area_ha" type="number" required min="0.01" step="any" /></label>
          <label>Plan length in years<input v-model.number="draft.horizon_years" type="number" required min="1" max="30" /></label>
        </div>
      </template>
      <template v-else-if="step === 2">
        <div class="grid">
          <label>Soil organic carbon (%)<input v-model.number="draft.soc_percent" type="number" required min="0" max="60" step="any" />
            <small class="muted">From your soil test report.</small></label>
          <label>Bulk density (g/cm3)<input v-model.number="draft.bulk_density" type="number" required min="0.3" max="2" step="any" />
            <small class="muted">Keep 1.3 if you do not know it.</small></label>
          <label>Soil pH (optional)<input v-model.number="draft.ph" type="number" min="0.1" max="13.9" step="any" />
            <small class="muted">Needed for the lime estimate.</small></label>
        </div>
      </template>
      <template v-else>
        <dl class="summary">
          <template v-for="[name, value] in summary" :key="name"><dt>{{ name }}</dt><dd>{{ value }}</dd></template>
        </dl>
        <fieldset>
          <legend>Documents you already hold</legend>
          <label v-for="name in documents" :key="name" class="check">
            <input v-model="draft.evidence" type="checkbox" :value="name" />{{ name }}
          </label>
        </fieldset>
        <label class="check">
          <input v-model="draft.require_human_for_carbon" type="checkbox" />Ask me to approve before the carbon result is final
        </label>
      </template>
      <div class="actions">
        <button v-if="step > 1" type="button" class="secondary" @click="step--">Back</button>
        <button type="submit">{{ step < 3 ? 'Next' : 'Create plan' }}</button>
      </div>
    </form>
  </template>
</template>
