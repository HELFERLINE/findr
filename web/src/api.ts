import { useEffect, useState } from 'react'

type Item<T> = T & { id: string; at: number }
export type Plan = Item<{ text: string; region: string; role: string; start: string }>
export type Competitor = Item<{ name: string; region: string; source_url: string; note: string }>
export type Forecast = Item<{ region: string; role: string; jobs_per_week: number; start: string; trend: string }>
export type Need = Item<{ region: string; role: string; required: number; available: number; start: string; reason: string }>
export type Option = { label: string; cost_eur: number; weeks: number; detail: string }
export type Decision = Item<{
  kind: 'budget' | 'hire' | 'shift' | 'other'; question: string; reason: string; options: Option[]
  chosen: number | null; need_id: string | null; candidate_id: string | null
  asked_by: string; topic: string; recommended: number; reversible: boolean; decided_by: string
}>
export type Mandate = Item<{ asked_by: string; topic: string; max_eur: number; learned_from: number; active: boolean }>
export type Candidate = Item<{
  name: string; role: string; region: string; source: string; source_url: string; why: string; message: string
  need_id: string | null; stage: 'found' | 'invited' | 'interviewed' | 'hired' | 'rejected'
}>
export type Interview = Item<{
  candidate_id: string; status: 'scheduled' | 'running' | 'done'; score: number | null; summary: string
  answers: { question: string; evidence: string; ok: boolean | null }[]
  interviewer_name: string; interviewer_voice: string
  started_at?: string
  ended_at?: string
}>
export type Questionnaire = Item<{ role: string; intro: string; questions: string[]; vision_hint: string }>
export type Activity = Item<{ agent: string; text: string; cost_eur: number }>
export type TalentPool = Item<{
  name: string; url: string; kind: 'uni' | 'verein' | 'gruppe' | 'firma' | 'jobboerse' | 'schule' | 'community' | 'other'
  region: string; place: string; reach_estimate: number; how_to_reach: string; why: string; message: string
  test_id: string; test_variant: number | null; need_id: string | null; draft_ready: boolean; status: 'found' | 'contacted' | 'active' | 'cold'
}>
export type Signal = Item<{
  source: string; kind: 'company' | 'market' | 'public' | 'jobs'; region: string; role: string
  metric: string; value: number | null; period: string; url: string; note: string
}>
export type Profile = Item<{
  key: string; industry: string; role: string; requirements: string[]; nice_to_have: string[]
  catchment_mode: 'bike' | 'transit' | 'car'; catchment_min: number; source_types: string[]; signal_queries: string[]
  red_flags: string[]; keywords: string[]; weights: Record<string, number>
}>
export type Company = Item<{
  name: string; industry: string; locations: string[]; wage_range: string; must_haves: string[]; no_gos: string[]; culture: string; notes: string
  website: string; offer: string; tone: string; benefits: string[]; employment_model: string
}>
export type Check = { item: string; must: boolean; status: 'erfuellt' | 'unbekannt' | 'nicht_erfuellt'; evidence: string }
export type Assessment = Item<{
  target_kind: string; target_id: string; profile_key: string; source: string; relevant: boolean; fit: number; trust: number
  checklist: Check[]; red_flags: { flag: string; reason: string; hard: boolean }[]
  next_action: 'einladen' | 'ansprechen' | 'behalten' | 'anreichern' | 'pruefen' | 'verwerfen'; reasons: string[]; enriched: boolean
}>
export type Lesson = Item<{ profile_key: string; source: string; rule: string; evidence: string; weight: number }>
export type Step = { key: string; label: string; status: 'offen' | 'laeuft' | 'fertig' | 'uebersprungen' | 'fehler'; detail: string }
export type Kaltstart = Item<{ text: string; url: string; status: 'laeuft' | 'fertig' | 'fehler'; steps: Step[]; need_id: string | null; profile_key: string; company: string }>
export type Feasibility = Item<{
  need_id: string; verdict: 'realistisch' | 'knapp' | 'unrealistisch'; summary: string
  numbers: Record<string, number | string>; reasons: string[]; decision_id: string | null
}>
export type Mission = Item<{
  agent: 'chef' | 'scout' | 'sourcer' | 'pruefer' | 'kanal' | 'researcher' | 'mailroom' | 'followup' | 'partner' | 'capacity'; region: string; role: string; goal: string; instructions: string
  budget_eur: number; status: 'queued' | 'running' | 'done' | 'failed'; result: string; why: string; need_id: string | null; cost_eur: number; source: string
}>
export type FollowUp = Item<{
  target_kind: 'pools' | 'candidates' | 'interviews'; target_id: string; rule: string; attempt: number
  channel: 'email' | 'sms' | 'phone' | 'activity'; text: string; why: string; due_at: number; slot_at: number | null; status: 'draft' | 'done' | 'cancelled'
}>
export type Skill = Item<{
  agent: string; name: string; description: string; instructions: string; source: 'library' | 'learned' | 'human'
  status: 'proposed' | 'active' | 'retired' | 'rejected'; version: number; why: string; decision_id: string | null
}>
export type Budget = Item<{ region: string; monthly_eur: number; spent_eur: number; month: string; note: string }>
export type Channel = Item<{
  need_id: string | null; plan_id: string; key: string; name: string; region: string; role: string; paid: boolean
  status: 'organisch' | 'empfohlen' | 'wartet' | 'aktiv' | 'abgelehnt'; group: string; cost_eur: number; cost_per_application_eur: number
  expected_applications: number; weeks: number; why: string; ad_text: string; source: string; decision_id: string | null
}>

export type Partner = Item<{
  name: string; region: string; place: string; address: string; cuisine: string; url: string; email: string; rating: number | null
  platform_status: 'not_listed' | 'competitor_only' | 'already_ours' | 'own_delivery' | 'unknown'; platforms: string[]; evidence: string[]
  score: number; next_action: string; reasons: string[]; message: string; outreach_status: 'none' | 'draft' | 'waiting' | 'sent'
  outbox_id: string | null; osm_id: string
}>
export type SourceRule = Item<{
  pattern: string; kind: 'allow' | 'prefer' | 'block'; deal: string; cost_factor: number; region: string; role: string
  reason: string; by: 'human' | 'agent'; active: boolean; decision_id: string | null
  evidence: RuleEvidence[]; confidence: number
}>
export type RuleEvidence = {
  type: 'own_outcomes' | 'regional_benchmark' | 'study' | 'competitor' | 'human'; claim: string; numbers: Record<string, number>
  url: string; quote: string; date: string; stance: 'for' | 'against' | 'neutral'
}
export type Hook = Item<{ name: string; events: string[]; url: string; filter: Record<string, string>; payload_template: string; preset: string; active: boolean }>
export type HookDelivery = Item<{ hook_id: string; event: string; status: 'ok' | 'failed'; http_code: number | null; ms: number; attempts: number; error: string }>
export type InboundHook = Item<{ name: string; target: 'candidates' | 'applications' | 'signals' | 'staff' | 'needs' | 'emails'; field_map: Record<string, string>; active: boolean }>
export type Workflow = Item<{
  name: string; when_event: string; filter: Record<string, string>; actions: Record<string, unknown>[]; active: boolean; approved: boolean
  runs: number; last_run: number | null; last_result: string
}>
export type OnboardingStep = {
  type: 'collect_documents' | 'create_record' | 'send_message' | 'schedule' | 'equipment' | 'trigger_action'
  label: string; status: 'pending' | 'done' | 'blocked' | 'waiting'; detail: string; action: string; at: number | null
}
export type OnboardingFlow = Item<{ company: string; role: string; source: string; steps: OnboardingStep[] }>
export type Onboarding = Item<{
  candidate_id: string; name: string; company: string; role: string; region: string; source: string; steps: OnboardingStep[]
  documents: Record<string, string>; status: 'running' | 'blocked' | 'done' | 'left'; started: number | null; done: number | null
  checkins: { day: number; at: number; rating: number | null; no_shows: number; shifts: number; risk: string; note: string }[]; risk: string; outcome: string
}>
export type SystemAction = Item<{
  name: string; system: string; mode: 'mock' | 'webhook' | 'mcp'; method: string; url: string; body_template: string
  connection_id: string; tool: string; approved: boolean; irreversible: boolean
}>
export type Talent = Item<{
  name: string; role: string; region: string; district: string; vehicle: string; driving_license: boolean; availability: string
  languages: string[]; experience: string; last_contact: string
  outcome: 'found' | 'invited' | 'interviewed' | 'hired' | 'rejected' | 'no_show' | 'withdrew' | 'not_hired_need_filled' | 'on_hold'; reject_reason: string; no_shows: number
  interview_score: number | null; campaign: string; candidate_id: string | null; reactivated: string[]; demo: boolean
  reason_codes: string[]; better_fit_roles: string[]; recontact_after: string; consent_other_employers: boolean; company: string; notes: string; rehire_ok: boolean | null
}>
export type Driver = Item<{
  region: string; role: string; name: string; key: string; mechanism: string; metric: string; effect_pct: number
  period_from: string; period_to: string; confidence: number; raw_pct: number | null; detrended_pct: number | null; expected_pct: number | null; status: 'confirmed' | 'plausible' | 'contradicted' | 'spurious'
  evidence_external: { source: string; url: string; quote: string; effect_pct: number | null }[]; evidence_company: string; note: string
}>

export type Message = Item<{ agent: string; author: 'human' | 'agent'; text: string; region: string; mission_id: string | null; kind: string }>
export type ChiefMessage = Item<{ audience: 'operator' | 'board'; role: 'user' | 'assistant'; text: string; conversation_id: string; done: string[] }>
export type Connection = Item<{
  kind: 'database' | 'mcp' | 'notion' | 'sheet' | 'slack' | 'email'; name: string; config: Record<string, unknown>
  status: 'testing' | 'ok' | 'error' | 'coming_soon'; last_sync: number | null; note: string; region: string; tools: string[]
}>
export type Email = Item<{
  from_addr: string; from_name: string; subject: string; text: string; attachments: string[]; source: string; message_id: string
  category: 'application' | 'reply' | 'question' | 'scheduling' | 'spam' | 'other' | ''; status: 'new' | 'assigned' | 'answered' | 'discarded'
  related_kind: string; related_id: string; summary: string; red_flags: string[]; draft_id: string
}>
export type OutboxMail = Item<{
  to: string; subject: string; body: string; related: string; campaign: string; status: 'draft' | 'approved' | 'sent' | 'failed'
  reason: string; decision_id: string | null; created_by: string
}>
export type CapacityPlan = Item<{
  region: string; role: string; need_id: string | null; employment_model: string; summary: string; reasoning: string; urgency: string; channel_hint: string
  weeks: { week: string; base_people: number; peak_people: number; kind: string; peak_weeks: number; drivers: string[] }[]
  mix: { count: number; form: string; covers: string; weeks: number; hours_per_week: number }[]; costs: Record<string, number | string>
}>
export type Staff = Item<{
  name: string; email: string; phone: string; region: string; role: string; status: 'active' | 'left'; left_at: string; left_reason: string
  rehire_ok: boolean | null; company: string; source: string
}>

export type Insight = Item<{
  kind: 'trend' | 'seasonality' | 'weather' | 'churn' | 'coverage_gap' | 'partner_gap' | 'source_quality' | 'peak_hours'
  title: string; detail: string; numbers: Record<string, number | string>; region: string; place: string; confidence: number
  suggested_goal: { text: string; role: string; region: string; count: number; start: string } | null; connection_id: string; how: string
}>

type Kinds = {
  followups: FollowUp
  plans: Plan; forecasts: Forecast; needs: Need; decisions: Decision; candidates: Candidate; competitors: Competitor
  interviews: Interview; questionnaires: Questionnaire; activities: Activity; signals: Signal; budgets: Budget; mandates: Mandate; pools: TalentPool
  profiles: Profile; companies: Company; assessments: Assessment; lessons: Lesson; missions: Mission; channels: Channel; connections: Connection; emails: Email; outbox: OutboxMail; capacity_plans: CapacityPlan; staff: Staff; skills: Skill
  kaltstarts: Kaltstart; feasibility: Feasibility
  messages: Message
  chief_messages: ChiefMessage
  drivers: Driver
  talents: Talent; onboarding_flows: OnboardingFlow; onboardings: Onboarding; system_actions: SystemAction
  hooks: Hook; hook_deliveries: HookDelivery; inbound_hooks: InboundHook; workflows: Workflow
  partners: Partner
  source_rules: SourceRule
  insights: Insight
}

type AnyItem = Item<unknown>
type List = { items: AnyItem[]; loaded: boolean; loading: boolean; stale: boolean; watchers: Set<(items: AnyItem[]) => void> }

/** Je Art eine Liste, geteilt von allen Stellen, die sie gerade zeigen. */
const lists = new Map<string, List>()

function show(list: List, items: AnyItem[]) {
  list.items = items
  list.watchers.forEach((watcher) => watcher(items))
}

async function load(kind: string, list: List) {
  list.stale = true
  if (list.loading) return
  list.loading = true
  while (list.stale && list.watchers.size) {
    list.stale = false
    try {
      const items = await send('GET', kind)
      list.loaded = true
      show(list, items)
    } catch (e) {
      console.error(e)
    }
  }
  list.loading = false
}

function watch(kind: string, watcher: (items: AnyItem[]) => void) {
  const list = lists.get(kind) ?? { items: [], loaded: false, loading: false, stale: false, watchers: new Set() }
  lists.set(kind, list)
  list.watchers.add(watcher)
  if (list.loaded) watcher(list.items)
  else if (!list.loading) load(kind, list)
  return () => {
    list.watchers.delete(watcher)
    if (!list.watchers.size && lists.get(kind) === list) lists.delete(kind)
  }
}

/** Der eine offene Strom dieses Tabs. Ein Browser hält höchstens sechs Verbindungen zum Server offen, über alle Tabs. */
export const stream = new EventSource('/api/stream')
stream.addEventListener('message', (e) => {
  if (e.data === 'ready') lists.forEach((list, kind) => load(kind, list))
})
stream.addEventListener('changes', (e) => {
  const { reload, items } = JSON.parse(e.data) as { reload: string[]; items: { kind: string; item: AnyItem }[] }
  for (const [kind, list] of lists) {
    const changed = new Map(items.filter((c) => c.kind === kind).map((c) => [c.item.id, c.item]))
    if (reload.includes(kind) || (changed.size && (list.loading || !list.loaded))) load(kind, list)
    else if (changed.size) {
      const kept = list.items.map((old) => {
        const item = changed.get(old.id) ?? old
        changed.delete(old.id)
        return item
      })
      show(list, [...kept, ...changed.values()])
    }
  }
})

/** Alle Objekte einer Art, immer aktuell. */
export function useItems<K extends keyof Kinds>(kind: K): Kinds[K][] {
  const [items, setItems] = useState<Kinds[K][]>([])
  useEffect(() => watch(kind, (now) => setItems(now as Kinds[K][])), [kind])
  return items
}

async function send(method: string, path: string, body?: unknown) {
  const r = await fetch(`/api/${path}`, { method, headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status} ${await r.text()}`)
  return r.json()
}

export const add = <K extends keyof Kinds>(kind: K, body: Partial<Kinds[K]>): Promise<Kinds[K]> => send('POST', kind, body)
export const update = <K extends keyof Kinds>(kind: K, id: string, body: Partial<Kinds[K]>): Promise<Kinds[K]> =>
  send('PATCH', `${kind}/${id}`, body)

export const euro = (n: number) =>
  n.toLocaleString('en-GB', { style: 'currency', currency: 'EUR', minimumFractionDigits: Number.isInteger(n) ? 0 : 2, maximumFractionDigits: Number.isInteger(n) ? 0 : 2 })
export const day = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })
export const initials = (name: string) => name.split(/\s+/).map((w) => w[0]).join('').slice(0, 2)
