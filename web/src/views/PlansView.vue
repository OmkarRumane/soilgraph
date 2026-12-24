<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { listPlans, type PlanSummary } from '../api'
import PlanList from '../components/PlanList.vue'

const plans = ref<PlanSummary[]>([])
const loading = ref(true)
const error = ref('')
const search = ref('')
const waitingOnly = ref(false)

const shown = computed(() =>
  plans.value.filter(
    (p) => (!waitingOnly.value || p.paused_for_human_review) && p.goal.toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)

async function load() {
  loading.value = true
  error.value = ''
  try {
    plans.value = await listPlans()
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <h1>My plans</h1>
  <div class="toolbar">
    <label>Search<input v-model="search" type="search" placeholder="Search by goal" /></label>
    <label class="check"><input v-model="waitingOnly" type="checkbox" />Waiting for approval only</label>
    <button type="button" class="secondary" :disabled="loading" @click="load">Refresh</button>
  </div>
  <p v-if="loading" role="status">Loading...</p>
  <p v-else-if="error" class="error" role="alert">{{ error }}</p>
  <div v-else-if="!plans.length" class="card">
    <p>You have no plans yet.</p>
    <RouterLink to="/new" class="button">Create your first plan</RouterLink>
  </div>
  <p v-else-if="!shown.length" class="muted">No plans match.</p>
  <PlanList v-else :plans="shown" />
</template>
