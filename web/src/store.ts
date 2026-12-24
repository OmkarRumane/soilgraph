import { reactive, ref, watch } from 'vue'
import { createPlan, type PlanRequest } from './api'

export const apiKey = ref(sessionStorage.getItem('soilgraph-key') ?? '')
watch(apiKey, (value) => sessionStorage.setItem('soilgraph-key', value))

export const emptyDraft = () => ({
  goal: '',
  region: '',
  climate: '',
  soc_percent: '' as number | '',
  bulk_density: 1.3 as number | '',
  ph: '' as number | '',
  area_ha: '' as number | '',
  horizon_years: 5 as number | '',
  evidence: [] as string[],
  require_human_for_carbon: true,
})

export const draft = reactive(emptyDraft())

export const creation = reactive({ busy: false, seconds: 0, error: '', planId: '' })

export async function startPlan(request: PlanRequest) {
  Object.assign(creation, { busy: true, seconds: 0, error: '', planId: '' })
  const timer = window.setInterval(() => creation.seconds++, 1000)
  try {
    creation.planId = (await createPlan(request)).thread_id
  } catch (e) {
    creation.error = e instanceof Error ? e.message : String(e)
  } finally {
    window.clearInterval(timer)
    creation.busy = false
  }
}
