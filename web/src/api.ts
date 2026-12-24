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
  escalation_reason: string | null
  results: Record<string, Result>
  reflections: { decision: string; reason: string }[]
  excluded_practices: string[]
}

async function call(path: string, apiKey: string, body?: unknown): Promise<Plan> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' }
  if (apiKey) headers['X-API-Key'] = apiKey
  const response = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body ? JSON.stringify(body) : undefined,
  })
  const data = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = data?.detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
  }
  return data as Plan
}

export const createPlan = (request: PlanRequest, apiKey: string) => call('/plans', apiKey, request)

export const getPlan = (id: string, apiKey: string) => call(`/plans/${encodeURIComponent(id)}`, apiKey)

export const resumePlan = (id: string, approved: boolean, apiKey: string) =>
  call(`/plans/${encodeURIComponent(id)}/resume`, apiKey, { approved })
