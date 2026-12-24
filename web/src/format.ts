const names: Record<string, string> = {
  finalized: 'Complete',
  rejected: 'Rejected',
  escalated: 'Needs attention',
  eligible: 'Eligible',
  needs_review: 'Needs review',
  not_eligible: 'Not eligible',
}

export const label = (value: string) => names[value] ?? value.replace(/_/g, ' ')

export const statusLabel = (status: string, waiting: boolean) => (waiting ? 'Waiting for approval' : label(status))

export const statusTone = (status: string, waiting: boolean) => {
  if (waiting || status === 'needs_review') return 'warn'
  if (status === 'finalized' || status === 'eligible') return 'good'
  if (status === 'rejected' || status === 'not_eligible' || status === 'escalated') return 'bad'
  return ''
}

export const when = (value: string) => new Date(value).toLocaleString()
