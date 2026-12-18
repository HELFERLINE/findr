import { useEffect, useSyncExternalStore } from 'react'

// Countries, markets and launch plans as the server knows them.

export type Status = 'live' | 'launching' | 'planned' | 'evaluating' | 'not_planned'
export type Stage = 'sourced' | 'screening' | 'interview' | 'offer' | 'hired' | 'rejected'
export type Milestone = { name: string; date: string; done: boolean }
export type Market = {
  id: string; country: string; city: string; ll: [number, number]; status: Status; progress: number
  milestones: Milestone[]; open_roles: number; hired: number; candidates: number
  /** From GET /api/management/expansion: live values override the seed and are listed in `live`. */
  source?: 'live' | 'seed'; live?: string[]; plan?: string; jobs_per_week?: number; monthly_budget_eur?: number
}
export type Country = {
  code: string; name: string; status: Status; progress: number; launch: string; owner: string
  revenue_eur: number; open_roles: number; candidates: number; hired: number; markets: Market[]
  source?: 'live' | 'seed'; live?: string[]
}
export type Candidate = { id: string; name: string; role: string; country: string; market: string; stage: Stage; date: string; score: number; source?: 'live' | 'seed' }
export type Plan = { country: string; phases: Milestone[]; budget_eur: number; spent_eur: number; risks: string[]; monthly_budget_eur?: number; source?: 'live' | 'seed' }

export const STATUS: Record<Status, { name: string; tone: string }> = {
  live: { name: 'Live', tone: 'ok' },
  launching: { name: 'Launching', tone: 'info' },
  planned: { name: 'Planned', tone: 'violet' },
  evaluating: { name: 'Evaluating', tone: 'warning' },
  not_planned: { name: 'Not planned', tone: '' },
}
export const STAGES: Stage[] = ['sourced', 'screening', 'interview', 'offer', 'hired', 'rejected']
export const STAGE_NAME: Record<Stage, string> = { sourced: 'Sourced', screening: 'Screening', interview: 'Interview', offer: 'Offer', hired: 'Hired', rejected: 'Rejected' }

/** Today as the data sees it: everything before is history, everything after is plan. */
export const TODAY = '2026-12-18'

/** Filled from GET /api/management/expansion; the web app has no numbers of its own. */
export const COUNTRIES: Country[] = []
export const CANDIDATES: Candidate[] = []
export const PLANS: Plan[] = []

const bus = new EventTarget()
let version = 0
let running: Promise<boolean> | null = null

/** Fetches the world again; calls that overlap share one request. */
export function loadLive(): Promise<boolean> {
  running ??= fetch('/api/management/expansion').then(async (r) => {
    if (!r.ok) return false
    const d = await r.json() as { countries: Country[]; candidates: Candidate[]; plans: Plan[] }
    COUNTRIES.splice(0, COUNTRIES.length, ...d.countries)
    CANDIDATES.splice(0, CANDIDATES.length, ...d.candidates)
    PLANS.splice(0, PLANS.length, ...d.plans)
    version++
    bus.dispatchEvent(new Event('world'))
    return true
  }).catch(() => false).finally(() => { running = null })
  return running
}

/** Draws the component again whenever the world arrives or changes. */
export function useWorld(): number {
  useEffect(() => { if (!version) void loadLive() }, [])
  return useSyncExternalStore((changed) => { bus.addEventListener('world', changed); return () => bus.removeEventListener('world', changed) }, () => version)
}

export const countryOf = (code: string) => COUNTRIES.find((c) => c.code === code)
export const planOf = (code: string) => PLANS.find((p) => p.country === code)
