<script setup lang="ts">
import { reactive } from 'vue'
import type { PlanRequest } from '../api'

defineProps<{ busy: boolean }>()
const emit = defineEmits<{ submit: [request: PlanRequest] }>()

const documents = ['baseline soil samples', 'land tenure proof', 'management records']

const form = reactive({
  goal: 'Restore soil organic carbon with cover crops',
  region: '',
  climate: 'semi-arid',
  soc_percent: 1.1,
  bulk_density: 1.3,
  ph: 6.2 as number | '',
  area_ha: 12,
  horizon_years: 5,
  evidence: [] as string[],
  require_human_for_carbon: true,
})

function submit() {
  emit('submit', {
    goal: form.goal,
    horizon_years: form.horizon_years,
    require_human_for_carbon: form.require_human_for_carbon,
    farm_profile: {
      region: form.region || undefined,
      climate: form.climate || undefined,
      soc_percent: form.soc_percent,
      bulk_density: form.bulk_density,
      ph: form.ph === '' ? undefined : form.ph,
      area_ha: form.area_ha,
      evidence: [...form.evidence],
    },
  })
}
</script>

<template>
  <form @submit.prevent="submit">
    <label>Goal<textarea v-model="form.goal" required minlength="5" rows="2" /></label>
    <div class="grid">
      <label>Region<input v-model="form.region" placeholder="e.g. Deccan plateau" /></label>
      <label>Climate<input v-model="form.climate" placeholder="e.g. semi-arid" /></label>
      <label>Soil organic carbon (%)<input v-model.number="form.soc_percent" type="number" required min="0" max="60" step="any" /></label>
      <label>Bulk density (g/cm3)<input v-model.number="form.bulk_density" type="number" required min="0.3" max="2" step="any" /></label>
      <label>Soil pH (optional)<input v-model.number="form.ph" type="number" min="0.1" max="13.9" step="any" /></label>
      <label>Area (ha)<input v-model.number="form.area_ha" type="number" required min="0.01" step="any" /></label>
      <label>Plan length (years)<input v-model.number="form.horizon_years" type="number" required min="1" max="30" /></label>
    </div>
    <fieldset>
      <legend>Documents you hold</legend>
      <label v-for="name in documents" :key="name" class="check">
        <input v-model="form.evidence" type="checkbox" :value="name" />{{ name }}
      </label>
    </fieldset>
    <label class="check">
      <input v-model="form.require_human_for_carbon" type="checkbox" />Require sign-off before the carbon result is final
    </label>
    <button type="submit" :disabled="busy">Create plan</button>
  </form>
</template>
