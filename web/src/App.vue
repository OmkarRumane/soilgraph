<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { createPlan, getPlan, resumePlan, type Plan, type PlanRequest } from './api'
import PlanForm from './components/PlanForm.vue'
import PlanView from './components/PlanView.vue'

const plan = ref<Plan | null>(null)
const error = ref('')
const busy = ref(false)
const seconds = ref(0)
const apiKey = ref('')
const planId = ref('')
let timer: number | undefined

async function run(action: () => Promise<Plan>) {
  busy.value = true
  error.value = ''
  seconds.value = 0
  timer = window.setInterval(() => seconds.value++, 1000)
  try {
    plan.value = await action()
    planId.value = plan.value.thread_id
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    window.clearInterval(timer)
    busy.value = false
  }
}

function submit(request: PlanRequest) {
  plan.value = null
  run(() => createPlan(request, apiKey.value))
}

const open = () => run(() => getPlan(planId.value.trim(), apiKey.value))

const decide = (approved: boolean) => run(() => resumePlan(plan.value!.thread_id, approved, apiKey.value))

onUnmounted(() => window.clearInterval(timer))
</script>

<template>
  <header>
    <h1>SoilGraph</h1>
    <p>Regenerative transition planning. Prototype: carbon values are illustrative, not certified.</p>
  </header>
  <main>
    <section class="panel">
      <PlanForm :busy="busy" @submit="submit" />
      <form class="lookup" @submit.prevent="open">
        <label>Open a saved plan<input v-model="planId" placeholder="Plan ID" /></label>
        <label>API key (only if the server requires one)<input v-model="apiKey" type="password" autocomplete="off" /></label>
        <button type="submit" class="secondary" :disabled="busy || !planId.trim()">Open</button>
      </form>
    </section>
    <section class="panel">
      <p v-if="busy" class="notice" role="status">Working... {{ seconds }}s. A plan can take a few minutes on a CPU.</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <PlanView v-if="plan" :plan="plan" :busy="busy" @decide="decide" />
      <p v-else-if="!busy" class="muted">Fill in the farm details to create a plan.</p>
    </section>
  </main>
</template>
