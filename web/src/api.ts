import { apiKey } from './store'

export interface FarmProfile {
  region?: string
  climate?: string
  soc_percent: number
  bulk_density: number
  ph?: number
  area_ha: number
  evidence: string[]
}

export interface PlanRequest {
  goal: string
  farm_profile: FarmProfile
  horizon_years: number
  require_human_for_carbon: boolean
}

export interface Step {
  practice: string
  start_year: number
  score: number
  citations: string[]
}

export interface Check {
  rule: string
  passed: boolean
  detail: string
  references?: Passage[]
}

export interface Passage {
  chunk_id: string
  source: string
  text: string
}

export interface Result {
  soc_stock_t_c_ha?: number
  lime_t_ha_to_6_5?: number
  practice?: string | null
  explanation?: string
  paths?: string[]
  schedule?: Step[]
  evidence?: { passages: Passage[] }[]
  soc_trajectory_t_c_ha?: number[]
  ph_trajectory?: number[]
  assumptions?: string[]
  status?: string
  net_tco2e_per_year?: number
  total_net_credits?: number
  missing_evidence?: string[]
  checks?: Check[]
  methodology?: string
}

export interface Plan {
  thread_id: string
  status: string
  paused_for_human_review: boolean
  can_approve: boolean
  escalation_reason: string | null
  results: Record<string, Result>
  reflections: { decision: string; reason: string }[]
  excluded_practices: string[]
}

export interface PlanSummary {
  thread_id: string
  goal: string
  status: string
  paused_for_human_review: boolean
  updated_at: string
}

async function call<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (apiKey.value) headers['X-API-Key'] = apiKey.value
  let response: Response
  try {
    response = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers,
      body: body ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new Error('Could not reach the SoilGraph server. Check that it is running.')
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401) throw new Error('This server needs an API key. Add it on the Help page.')
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
  }
  return data as T
}

export const createPlan = (request: PlanRequest) => call<Plan>('/plans', request)

export const listPlans = () => call<PlanSummary[]>('/plans')

export const getPlan = (id: string) => call<Plan>(`/plans/${encodeURIComponent(id)}`)

export const resumePlan = (id: string, approved: boolean) =>
  call<Plan>(`/plans/${encodeURIComponent(id)}/resume`, { approved })

export const getHealth = () => call<Record<string, boolean>>('/health')
