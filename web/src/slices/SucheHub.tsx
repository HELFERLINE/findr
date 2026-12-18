import { Database, Play, RefreshCw } from 'lucide-react'
import { useCallback, useEffect, useState, type ReactNode } from 'react'
import { euro, useItems } from '../api'
import { Badge, FromAgent, Page, Panel, Parts } from '../ui'
import { ActionError, postJson, useAction } from './useAction'
import { SucheInbox, SucheOutbox } from './SucheMail'
import { SucheOnboarding } from './SucheOnboarding'
import { SucheInsights } from './SucheInsights'

/** Data: everything the search and data part delivers, read only, with a status per source (live, empty, error). */

type Source = { key: string; title: string; what: string; url: string; mcp?: boolean }
type Result = { status: 'live' | 'empty' | 'error' | 'loading'; data?: unknown; error?: string }

const REGION = 'Singapore'
const SOURCES: Source[] = [
  { key: 'coverage', title: 'Data coverage', what: 'How much the agents know about this case, how fresh it is, and what is still missing.', url: `/api/suche/feeds/coverage?region=${REGION}` },
  { key: 'signals', title: 'Signals', what: 'Market, jobs, weather, events, public, company data and live trends, as the forecast reads them.', url: '/api/signals' },
  { key: 'drivers', title: 'Demand drivers', what: 'Researcher: weather, holidays, events checked against company data (confirmed, plausible, spurious).', url: `/api/suche/research/drivers?region=${REGION}` },
  { key: 'capacity', title: 'Capacity plan', what: 'Base load and peak, mix of fixed staff and flexible riders, costs.', url: `/api/suche/capacity?region=${REGION}` },
  { key: 'competitors', title: 'Competitors', what: 'Who hires the same role in the area, with link and note.', url: '/api/competitors' },
  { key: 'pools', title: 'Talent pools', what: 'Places where suitable people are: unis, clubs, groups, job boards.', url: '/api/pools' },
  { key: 'memory', title: 'Talent memory', what: 'Everyone we met before: on hold, recontact, do not contact.', url: '/api/suche/memory' },
  { key: 'staff', title: 'Outcomes and staff check', what: 'Current and former staff, so nobody is contacted twice and hires feed back into scoring.', url: '/api/staff' },
  { key: 'partners', title: 'Partners', what: 'Restaurants per zone and their platform status (utilization: riders or partners?).', url: `/api/suche/partners?region=${REGION}` },
  { key: 'connections', title: 'Connections', what: 'Databases, MCP servers, Notion, e-mail and IMAP the agents can use.', url: '/api/suche/connect' },
  { key: 'inbox', title: 'E-mail inbox', what: 'Incoming mails, classified and linked to people or pools.', url: '/api/suche/email/inbox' },
  { key: 'outbox', title: 'E-mail outbox', what: 'Drafts and sent mails. Nothing goes out without approval.', url: '/api/suche/email/outbox' },
  { key: 'followup', title: 'Follow-up queue', what: 'What the follow-up agent does next: nudges, slots, reminders, no-shows.', url: '/api/suche/followup/queue' },
  { key: 'onboarding', title: 'Onboardings and check-ins', what: 'Hired people on their way to the first shift, with check-ins.', url: '/api/suche/onboarding' },
  { key: 'automations', title: 'Automations', what: 'Webhooks, deliveries and workflows to other systems.', url: '/api/suche/hooks' },
  { key: 'agents', title: 'Agents', what: 'The search team with role, current mission and charter.', url: `/api/suche/agents?region=${REGION}` },
  { key: 'skills', title: 'Agent skills and reviews', what: 'Skills each agent has installed, proposed or retired.', url: '/api/suche/hirn/skills' },
  { key: 'llm', title: 'Grok usage', what: 'Calls via the xAI API or the Grok Build CLI, cache hits, cost.', url: '/api/suche/llm/stats' },
  { key: 'mcp', title: 'MCP server', what: 'Tools other agents can call at /mcp/suche/.', url: '/mcp/suche/', mcp: true },
]

const LABEL_KEYS = ['name', 'title', 'question', 'subject', 'text', 'goal', 'label', 'metric', 'key', 'agent', 'region', 'id']
const SUB_KEYS = ['note', 'why', 'summary', 'status', 'kind', 'source', 'region', 'role', 'description', 'result', 'action']

/** Interne (oft deutsche) Schlüssel als lesbare englische Namen. */
const NAMES: Record<string, string> = {
  machbarkeit: 'Feasibility', lohn_markt_median: 'Market wage (median)', konkurrenz_offene_stellen: 'Competitor openings', pool_wechselbereit: 'People open to a move',
  gastro_30km: 'Restaurants within 30 km', offene_stellen: 'Open positions', einwohner: 'Population', stellenanzeige: 'Job ad', treffer: 'Search hit',
  pv_foerderung: 'PV subsidy', live_trend: 'Live trend', jobs_per_week: 'Jobs per week', available_staff: 'Available staff', betriebe_elektro_pv_30km: 'Electrical firms within 30 km',
  lieferdienst_nachfrage: 'Delivery demand', studierende: 'Students', einsatzzahlen_rettung: 'Ambulance call volume', paketaufkommen: 'Parcel volume',
  company: 'Company data', market: 'Market', jobs: 'Job market', public: 'Public figures', weather: 'Weather', events: 'Events',
  event: 'Event', event_holiday: 'Holiday', weather_rain: 'Rain', weather_cold: 'Cold', weather_heat: 'Heat',
  realistisch: 'realistic', knapp: 'tight', unrealistisch: 'unrealistic', laeuft: 'running', fertig: 'done', fehler: 'error', offen: 'open', uebersprungen: 'skipped',
  einladen: 'invite', ansprechen: 'reach out', anreichern: 'dig deeper', pruefen: 'review', verwerfen: 'drop', behalten: 'keep',
}
const human = (v: string) => (/^[a-z0-9]+(_[a-z0-9]+)*$/.test(v) ? (v.charAt(0).toUpperCase() + v.slice(1)).replaceAll('_', ' ') : v)
const nice = (v: string) => NAMES[v] ?? NAMES[v.toLowerCase()] ?? human(v)
const HIDDEN = new Set(['id', 'at', 'need_id', 'candidate_id', 'target_id', 'decision_id', 'plan_id', 'pool_id', 'session_id', 'raw'])
const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
const isStamp = (k: string, v: unknown) => typeof v === 'number' && v > 1.5e9 && v < 4e9 && (k === 'at' || k.endsWith('_at') || k === 'last')

function label(x: unknown): [string, string] {
  if (x === null || typeof x !== 'object') return [String(x), '']
  const o = x as Record<string, unknown>
  const raw = LABEL_KEYS.filter((k) => !HIDDEN.has(k)).map((k) => o[k]).find((v) => typeof v === 'string' && v) as string | undefined
  const main = raw ? nice(raw) : undefined
  const sub = SUB_KEYS.filter((k) => typeof o[k] === 'string' || typeof o[k] === 'number').map((k) => nice(String(o[k]))).filter((v) => v && v !== main).slice(0, 3)
  if (typeof o.value === 'number') sub.unshift(o.value.toLocaleString('en-GB'))
  if (isStamp('at', o.at)) sub.push(clock(o.at as number))
  return [main ?? 'Entry', sub.join(', ')]
}

/** Aus beliebigem JSON: die größte Liste als Einträge, einfache Werte oben als Fakten. */
function summarize(data: unknown): { items: unknown[]; facts: [string, string][] } {
  if (Array.isArray(data)) return { items: data, facts: [] }
  if (!data || typeof data !== 'object') return { items: [], facts: [] }
  const o = data as Record<string, unknown>
  let items: unknown[] = []
  for (const v of Object.values(o)) if (Array.isArray(v) && v.length > items.length) items = v
  if (!items.length) {  // Objekt von Objekten (z. B. Quelle -> Werte)
    const nested = Object.entries(o).filter(([, v]) => v && typeof v === 'object' && !Array.isArray(v))
    if (nested.length >= 2) items = nested.map(([k, v]) => ({ name: k, ...(v as object) }))
  }
  const facts = Object.entries(o)
    .filter(([k, v]) => !HIDDEN.has(k) && !k.endsWith('_id') && ['string', 'number', 'boolean'].includes(typeof v) && String(v).length < 60)
    .slice(0, 6).map(([k, v]) => [nice(k).replaceAll('_', ' '), isStamp(k, v) ? clock(v as number) : typeof v === 'number' ? v.toLocaleString('en-GB') : nice(String(v))] as [string, string])
  return { items, facts }
}

export async function mcpTools(): Promise<unknown> {
  const head: Record<string, string> = { 'content-type': 'application/json', accept: 'application/json, text/event-stream' }
  const call = async (body: object) => {
    const r = await fetch('/mcp/suche/', { method: 'POST', headers: head, body: JSON.stringify(body) })
    if (!r.ok && r.status !== 202) throw new Error(`MCP ${r.status}`)
    const sid = r.headers.get('mcp-session-id')
    if (sid) head['mcp-session-id'] = sid
    const text = await r.text()
    const line = text.split('\n').find((l) => l.startsWith('data:'))
    return line ? JSON.parse(line.slice(5)) : text ? JSON.parse(text) : {}
  }
  await call({ jsonrpc: '2.0', id: 1, method: 'initialize', params: { protocolVersion: '2025-06-18', capabilities: {}, clientInfo: { name: 'data-page', version: '1' } } })
  await call({ jsonrpc: '2.0', method: 'notifications/initialized' })
  const list = await call({ jsonrpc: '2.0', id: 2, method: 'tools/list' })
  return list?.result?.tools ?? []
}

async function load(s: Source): Promise<Result> {
  try {
    let data: unknown
    if (s.mcp) data = await mcpTools()
    else {
      const r = await fetch(s.url)
      if (!r.ok) return { status: 'error', error: `HTTP ${r.status}` }
      data = await r.json()
    }
    const { items, facts } = summarize(data)
    return { status: items.length || facts.some(([, v]) => v !== '0' && v !== 'false') ? 'live' : 'empty', data }
  } catch (e) {
    return { status: 'error', error: e instanceof Error ? e.message : String(e) }
  }
}

const tone = { live: 'ok', empty: '', error: 'critical', loading: 'info' } as const

type Cap = { role: string; region: string; summary: string; weeks: { base_people: number; peak_people: number }[]; mix: { count: number; form: string; covers: string }[]
  costs: { horizon_weeks: number; all_fixed_eur: number; recommended_mix_eur: number; order_based_eur: number } }

/** Capacity: lesbare Zusammenfassung statt Rohfelder. */
function CapacityView({ c }: { c: Cap }) {
  const base = Math.max(0, ...(c.weeks ?? []).map((w) => w.base_people))
  const peak = Math.max(0, ...(c.weeks ?? []).map((w) => w.peak_people))
  return (
    <>
      <dl className="hx-kv">
        <div><dt>Base load</dt><dd>{base} people ({c.role}, {c.region})</dd></div>
        <div><dt>Peak on top</dt><dd>up to {peak} more</dd></div>
        {c.costs && <div><dt>Cost over {c.costs.horizon_weeks} weeks</dt><dd>{euro(c.costs.recommended_mix_eur)} with the mix, {euro(c.costs.all_fixed_eur)} all fixed, {euro(c.costs.order_based_eur)} order-based</dd></div>}
      </dl>
      <ul className="hx-stack">{(c.mix ?? []).map((m) => <li key={m.form} className="hx-cell-lines"><span className="strong">{m.count} × {m.form}</span><span className="hx-cell-sub">{m.covers}</span></li>)}</ul>
      {c.summary && <FromAgent>{c.summary}</FromAgent>}
    </>
  )
}

type Cov = { quality: number; signals: number; gaps: string[]; by_kind: Record<string, { count: number; latest_at: number }> }

/** Coverage: Qualität, Signale je Art, Lücken mit Knopf zum Füllen. */
function CoverageView({ c, onFill, busy }: { c: Cov; onFill: () => void; busy: boolean }) {
  return (
    <>
      <dl className="hx-kv">
        <div><dt>Quality</dt><dd>{c.quality}/100</dd></div>
        <div><dt>Signals</dt><dd>{c.signals}{Object.keys(c.by_kind ?? {}).length > 0 && ` (${Object.entries(c.by_kind).map(([k, n]) => `${nice(k)} ${n.count}${n.latest_at ? ` (latest ${clock(n.latest_at)})` : ''}`).join(', ')})`}</dd></div>
      </dl>
      {c.gaps?.length > 0 && (
        <>
          <ul className="hx-stack">{c.gaps.map((g) => <li key={g}><Badge tone="warning">gap</Badge> {g}</li>)}</ul>
          <button className="hx-btn hx-btn--sm self-start" disabled={busy} onClick={onFill}>
            {busy ? <span className="hx-spinner" /> : <RefreshCw size={14} />}{busy ? 'Filling...' : 'Fill gaps'}
          </button>
        </>
      )}
    </>
  )
}

function Section({ s, r, onFill, filling, extra }: { s: Source; r: Result; onFill: () => void; filling: boolean; extra?: ReactNode }) {
  const custom = r.status === 'live' && r.data && typeof r.data === 'object' && !Array.isArray(r.data)
    ? s.key === 'capacity' && 'mix' in (r.data as object) ? <CapacityView c={r.data as Cap} />
      : s.key === 'coverage' && 'gaps' in (r.data as object) ? <CoverageView c={r.data as Cov} onFill={onFill} busy={filling} /> : null
    : null
  const sum = summarize(r.data)
  const { items, facts } = custom ? { items: [] as unknown[], facts: [] as [string, string][] } : sum
  return (
    <Panel title={s.title} meta={<span className="hx-row">{r.status === 'live' && <span className="hx-count">{custom ? sum.items.length : items.length}</span>}{(r.status === 'error' || r.status === 'loading') && <Badge tone={tone[r.status]}>{r.status}</Badge>}</span>}>
      <p className="hx-ink-2">{s.what}</p>
      {extra}
      {custom}
      {facts.length > 0 && <dl className="hx-kv">{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>}
      {items.length > 0 && (
        <ul className="hx-stack">
          {items.slice(-5).reverse().map((x, i) => {
            const [main, sub] = label(x)
            return <li key={i} className="hx-cell-lines"><span className="strong">{main.slice(0, 120)}</span>{sub && <span className="hx-cell-sub one-line" title={sub}>{sub}</span>}</li>
          })}
        </ul>
      )}
      {r.status === 'empty' && (
        <div className="hx-empty">
          <p>Nothing here yet.</p>
          {!extra && <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={filling} onClick={onFill}>{filling ? 'Refreshing…' : 'Refresh all data'}</button>}
        </div>
      )}
      {r.status === 'error' && <p className="hx-ink-2">Endpoint failed: {r.error}. The part may not be loaded on this server.</p>}
      <a className="hx-link hx-cell-sub self-start" href={s.mcp ? undefined : s.url} target="_blank" rel="noopener" title={s.mcp ? 'POST /mcp/suche/ (tools/list)' : `GET ${s.url}`}>API</a>
    </Panel>
  )
}

type Health = { agent: string; name: string; role: string; light: 'green' | 'yellow' | 'red' | 'grey'; why: string; idle_min: number | null; failed: number; last_error: string }
type Value = {
  cost_eur: number; grok_usd_this_run: number; pools: number; reach: number; candidates: number; invited: number; hired: number
  cost_per_invite: number | null; cost_per_hire: number | null
  classic: { agency_per_hire: [number, number]; recruiter_per_hire: number; agency_for_our_hires: [number, number]; recruiter_for_our_hires: number }
  assumptions: string[]
}
const lightTone = { green: 'ok', yellow: 'warning', red: 'critical', grey: '' } as const
const stepTone = { fertig: 'ok', laeuft: 'violet', fehler: 'critical', uebersprungen: '', offen: '' } as const

function HealthBar({ health }: { health: Health[] }) {
  return (
    <div className="hx-row wrap">
      {health.map((h) => (
        <span key={h.agent} title={`${h.role}\n${h.why}${h.last_error ? `\nLast error: ${h.last_error}` : ''}`}>
          <Badge tone={lightTone[h.light]}>{h.name}{h.idle_min !== null ? `, ${h.idle_min} min` : ''}{h.failed ? `, ${h.failed} failed` : ''}</Badge>
        </span>
      ))}
    </div>
  )
}

function Roi({ v }: { v: Value }) {
  const [hires, setHires] = useState(10)
  const [salary, setSalary] = useState(26000)
  const [agencyPct, setAgencyPct] = useState(20)
  const [hours, setHours] = useState(12)
  const [rate, setRate] = useState(45)
  const findrPerHire = v.cost_per_hire ?? v.cost_per_invite ?? 5  // aus echten Daten, sonst Annahme
  const reviewHours = 1.5  // ein Mensch prüft Entscheidungen und Interviews pro Hire
  const agency = hires * salary * agencyPct / 100
  const recruiter = hires * hours * rate
  const findr = hires * (findrPerHire + reviewHours * rate)
  const classic = Math.min(agency, recruiter)
  const save = classic - findr
  const num = (label: string, val: number, set: (n: number) => void, step = 1) => (
    <label className="hx-field"><span className="hx-label">{label}</span>
      <input className="hx-input" type="number" step={step} value={val} onChange={(e) => set(Number(e.target.value) || 0)} /></label>
  )
  return (
    <div className="hx-stack">
      <span className="strong">Business case calculator</span>
      <div className="hx-row wrap gap-3">
        {num('Hires per month', hires, setHires)}{num('Yearly salary (€)', salary, setSalary, 1000)}{num('Agency fee (%)', agencyPct, setAgencyPct)}
        {num('Recruiter hours per hire', hours, setHours)}{num('Recruiter cost per hour (€)', rate, setRate)}
      </div>
      <dl className="hx-kv">
        <div><dt>Agency per month</dt><dd>{euro(agency)}</dd></div>
        <div><dt>In-house recruiter per month</dt><dd>{euro(recruiter)}</dd></div>
        <div><dt>Findr per month</dt><dd>{euro(findr)} <span className="hx-ink-2">({euro(findrPerHire)} per hire {v.cost_per_hire !== null ? 'from our data' : v.cost_per_invite !== null ? '(cost per invite, no hire yet)' : '(assumption)'} + {reviewHours} h human review)</span></dd></div>
        <div><dt>Saving vs. cheaper classic way</dt><dd><b>{euro(save)}</b> per month, <b>{euro(save * 12)}</b> per year</dd></div>
      </dl>
      <p className="hx-cell-sub">You set the inputs; Findr cost per hire comes from this database (Grok, Olostep, ads booked); human review {reviewHours} h per hire at your recruiter rate; ads and onboarding costs are the same in every way and left out.</p>
    </div>
  )
}

function ValueCard({ v }: { v: Value }) {
  const [a0, a1] = v.classic.agency_for_our_hires
  return (
    <Panel title="Value" meta={<Badge tone="violet">from the database</Badge>}>
      <dl className="hx-kv">
        <div><dt>Spent on the search</dt><dd>{euro(v.cost_eur)} <span className="hx-ink-2">(Grok this run ${v.grok_usd_this_run.toFixed(2)})</span></dd></div>
        <div><dt>Talent pools</dt><dd>{v.pools} pools, reach about {v.reach.toLocaleString('en-GB')} people</dd></div>
        <div><dt>Candidates</dt><dd>{v.candidates} found, {v.invited} invited so far, {v.hired} hired</dd></div>
        <div><dt>Cost per invite</dt><dd>{v.cost_per_invite === null ? '–' : euro(v.cost_per_invite)}</dd></div>
        <div><dt>Cost per hire</dt><dd>{v.cost_per_hire === null ? '– (no hire yet)' : euro(v.cost_per_hire)}</dd></div>
        <div><dt>Staffing agency, per hire</dt><dd>{euro(v.classic.agency_per_hire[0])} to {euro(v.classic.agency_per_hire[1])}</dd></div>
        <div><dt>In-house recruiter, per hire</dt><dd>{euro(v.classic.recruiter_per_hire)}</dd></div>
        {v.hired > 0 && <div><dt>Classic for our {v.hired} hires</dt><dd>{euro(a0)} to {euro(a1)} (agency)</dd></div>}
      </dl>
      <Roi v={v} />
    </Panel>
  )
}

function Cases({ ids }: { ids: { case: string; kaltstart_id: string }[] }) {
  const runs = useItems('kaltstarts')
  if (!ids.length) return null
  return (
    <Panel title="3 cases in parallel" meta={<span className="hx-ink-2">same agents, different industries</span>}>
      {ids.map(({ case: name, kaltstart_id }) => {
        const r = runs.find((x) => x.id === kaltstart_id)
        const done = r ? r.steps.filter((s) => s.status === 'fertig' || s.status === 'uebersprungen').length : 0
        const now = r?.steps.find((s) => s.status === 'laeuft') ?? r?.steps.findLast((s) => s.detail)
        return (
          <div key={kaltstart_id} className="hx-cell-lines">
            <span className="hx-row"><span className="strong">{name}</span><span className="hx-spacer" />
              <Badge tone={r?.status === 'fertig' ? 'ok' : r?.status === 'fehler' ? 'critical' : 'violet'}>{r?.status === 'fertig' ? 'Done' : r?.status === 'fehler' ? 'Error' : `${done} of ${r?.steps.length ?? 8}`}</Badge></span>
            <div className="meter"><i style={{ width: `${r ? (100 * done) / r.steps.length : 0}%` }} /></div>
            {now && <FromAgent>{now.label}{now.detail ? `: ${now.detail}` : ''} <Badge tone={stepTone[now.status]}>{NAMES[now.status] ?? now.status}</Badge></FromAgent>}
          </div>
        )
      })}
    </Panel>
  )
}

type FeedRun = { run_id: string; status: string; elapsed_s: number; error: string; sources: { source: string; status: string; signals: number | null; seconds: number | null; error: string }[] }
const feedTone: Record<string, string> = { done: 'ok', running: 'violet', waiting: '', timeout: 'warning', error: 'critical' }
const feedName: Record<string, string> = { weather: 'Weather', events: 'Events', jobs: 'Job market', inbound: 'Market and public signals' }

function FeedProgress({ run }: { run: FeedRun }) {
  return (
    <Panel title="Refreshing data feeds" meta={<Badge tone={feedTone[run.status] ?? ''}>{run.status === 'running' ? `running, ${Math.round(run.elapsed_s)} s` : `${run.status}, ${Math.round(run.elapsed_s)} s`}</Badge>}>
      <div className="hx-row wrap gap-3">
        {run.sources.map((x) => (
          <span key={x.source} className="hx-row" title={x.error}>
            {x.status === 'running' && <span className="hx-spinner" />}
            <Badge tone={feedTone[x.status] ?? ''}>{feedName[x.source] ?? x.source}: {x.status}{x.signals !== null ? `, ${x.signals} signals` : ''}{x.seconds !== null ? `, ${x.seconds} s` : ''}</Badge>
          </span>
        ))}
      </div>
      {run.error && <p className="hx-ink-2">{run.error}</p>}
    </Panel>
  )
}

export default function SucheHub() {
  const [health, setHealth] = useState<Health[]>([])
  const [value, setValue] = useState<Value | null>(null)
  const [cases, setCases] = useState<{ case: string; kaltstart_id: string }[]>([])
  const tops = useCallback(() => {
    fetch('/api/suche/health').then((r) => (r.ok ? r.json() : [])).then(setHealth).catch(() => setHealth([]))
    fetch('/api/suche/value').then((r) => (r.ok ? r.json() : null)).then(setValue).catch(() => setValue(null))
  }, [])
  useEffect(() => {
    tops()
    const t = setInterval(tops, 10000)
    return () => clearInterval(t)
  }, [tops])
  const [results, setResults] = useState<Record<string, Result>>({})
  const action = useAction()
  const reload = useCallback(async () => {
    setResults((old) => Object.fromEntries(SOURCES.map((s) => [s.key, old[s.key] ?? { status: 'loading' }])))
    const pairs = await Promise.all(SOURCES.map(async (s) => [s.key, await load(s)] as const))
    setResults(Object.fromEntries(pairs))
  }, [])
  useEffect(() => { reload() }, [reload])
  const counts = { live: 0, empty: 0, error: 0, loading: 0 }
  SOURCES.forEach((s) => { counts[(results[s.key] ?? { status: 'loading' }).status] += 1 })
  const [feed, setFeed] = useState<FeedRun | null>(null)
  const refresh = () => action.run('refresh', async () => {
    const start = (await postJson('/api/suche/feeds/refresh', { region: REGION, role: '' }, 15000)) as { run_id: string }
    // Fortschritt je Quelle live abfragen, bis der Lauf fertig ist (der Server antwortet sofort)
    for (let i = 0; i < 240; i++) {
      const r = await fetch(`/api/suche/feeds/refresh/status?run_id=${start.run_id}`)
      if (!r.ok) throw new Error(`Status ${r.status}`)
      const run = (await r.json()) as FeedRun
      setFeed(run)
      if (run.status !== 'running') break
      await new Promise((ok) => setTimeout(ok, 1500))
    }
    await reload()
    tops()
  })
  const needs = useItems('needs')
  const need = needs.findLast((n) => n.region === REGION && n.required > n.available) ?? needs.findLast((n) => n.region === REGION)
  const card = useAction()
  const act = (key: string, fn: () => Promise<unknown>) => card.run(key, async () => { await fn(); await reload(); tops() })
  const btn = (key: string, label: string, fn: () => Promise<unknown>, disabled = false) => (
    <button className="hx-btn hx-btn--sm self-start" disabled={!!card.busy || disabled} onClick={() => act(key, fn)}>
      {card.busy === key ? <span className="hx-spinner" /> : <Play size={14} />}{card.busy === key ? 'Working...' : label}
    </button>
  )
  const extras: Record<string, ReactNode> = {
    partners: btn('partners', 'Scan for restaurants', () => postJson('/api/suche/partners/scan', { region: REGION, max_eur: 0.1 }, 120000)),
    memory: btn('memory', need ? `Rediscover for ${need.role} ${need.region}` : 'Rediscover (no need yet)', () => postJson('/api/suche/memory/rediscover', { need_id: need?.id, limit: 5 }, 60000), !need),
    drivers: btn('drivers', 'Run research', () => postJson('/api/suche/research/run', { region: REGION, role: need?.role ?? 'Food-Rider', max_eur: 0.2 }, 120000)),
    capacity: btn('capacity', 'Recalculate', async () => { const r = await fetch(`/api/suche/capacity?region=${REGION}&refresh=true`); if (!r.ok) throw new Error(`Server error ${r.status}: ${(await r.text()).slice(0, 120)}`) }),
    staff: btn('staff', 'Import staff and check', () => postJson('/api/suche/staff/demo', {}, 60000)),
    followup: btn('followup', 'Run follow-up round', () => postJson('/api/suche/followup/tick', {}, 60000)),
    connections: <a className="hx-btn hx-btn--sm self-start" href="#integrations">Open integrations</a>,
  }
  const runCases = () => action.run('cases', async () => {
    setCases((await postJson('/api/suche/cases/run', {}, 30000)) as { case: string; kaltstart_id: string }[])
  })
  return (
    <Page className="cast" title="Data" meta={<span className="hx-ink-2"><Parts of={[REGION, `${counts.live} live`, counts.empty > 0 && `${counts.empty} empty`, counts.error > 0 && `${counts.error} with an error`]} /></span>}
      actions={
        <span className="hx-row">
        <button className="hx-btn" disabled={action.busy === 'cases'} onClick={runCases} title="Food riders in Singapore, paramedics in Vienna and parcel couriers in Waldviertel at once, through the cold start">
          {action.busy === 'cases' ? <span className="hx-spinner" /> : <Play size={16} />}{action.busy === 'cases' ? 'Starting...' : 'Run 3 cases in parallel'}
        </button>
        <button className="hx-btn hx-btn--primary" data-key="r" disabled={action.busy === 'refresh'} onClick={refresh}>
          {action.busy === 'refresh' ? <span className="hx-spinner" /> : <RefreshCw size={16} />}{action.busy === 'refresh' ? 'Refreshing...' : 'Refresh all data'}
        </button>
        </span>
      }>
      <ActionError error={action.error} />
      {feed && <FeedProgress run={feed} />}
      {health.length > 0 && <HealthBar health={health} />}
      <div className="mt-4"><SucheInsights /></div>
      <div className="two two--cases mt-4">
        {value ? <ValueCard v={value} /> : <Panel title="Value"><p className="hx-ink-2">Loading the numbers …</p></Panel>}
        <div className="hub-cases"><Cases ids={cases} /></div>
      </div>
      <ActionError error={card.error} />
      <div className="two mt-4">
        <SucheOutbox />
        <div className="hx-stack"><SucheInbox /><SucheOnboarding /></div>
      </div>
      <p className="hx-row hx-ink-2"><Database size={16} />What the agents found. Empty boxes fill once they run.</p>
      <div className="hub">
        {SOURCES.map((s) => <Section key={s.key} s={s} r={results[s.key] ?? { status: 'loading' }} onFill={refresh} filling={action.busy === 'refresh'} extra={extras[s.key]} />)}
      </div>
    </Page>
  )
}
