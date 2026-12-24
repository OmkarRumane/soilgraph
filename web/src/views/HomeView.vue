<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { listPlans, type PlanSummary } from '../api'
import PlanList from '../components/PlanList.vue'

const recent = ref<PlanSummary[]>([])

onMounted(async () => {
  recent.value = await listPlans().then((plans) => plans.slice(0, 3)).catch(() => [])
})
</script>

<template>
  <section class="hero">
    <h1>Plan how to restore your soil</h1>
    <p>Describe your farm and goal. SoilGraph suggests practices year by year, shows its sources and checks carbon-credit rules.</p>
    <RouterLink to="/new" class="button">Start a new plan</RouterLink>
  </section>
  <ol class="steps">
    <li class="card"><strong>1. Tell us about the farm</strong><span>Location, soil test results and area.</span></li>
    <li class="card"><strong>2. Get a plan</strong><span>Practices by year, with a soil carbon forecast.</span></li>
    <li class="card"><strong>3. Review and approve</strong><span>You decide before the carbon result is final.</span></li>
  </ol>
  <section v-if="recent.length">
    <h2>Recent plans</h2>
    <PlanList :plans="recent" />
    <RouterLink to="/plans">See all plans</RouterLink>
  </section>
</template>
