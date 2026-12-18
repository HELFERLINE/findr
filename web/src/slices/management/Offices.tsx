import { useEffect, useState } from 'react'
import { ArrowRight, CalendarPlus, Compass, LayoutGrid, Megaphone, Search, UserCheck, Video, X, type LucideIcon } from 'lucide-react'
import { add, day, euro, useItems, type Activity } from '../../api'
import { Page } from '../../ui'
import { Dm, TONE, isManager, useOffice, type Agent } from '../Buero'
import { ActionError, useAction } from '../useAction'
import { clock } from './data'
import { entries } from './feed'
import { STEPS, byUrgency, isDue, keyOf, usePlaces, type Place } from './places'
import './offices.css'

const STEP_NAME = { found: 'Found', invited: 'Invited', interviewed: 'Interviewed', hired: 'Hired' }
const AT: Record<string, (typeof STEPS)[number]> = { scout: 'found', sourcer: 'found', kanal: 'found', pruefer: 'invited', gespraech: 'interviewed' }
const ICON: Record<string, LucideIcon> = { scout: Compass, sourcer: Search, kanal: Megaphone, pruefer: UserCheck, gespraech: Video }
const link = (name: string) => `#organization/offices/${encodeURIComponent(name)}`
const short = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', ...(iso.slice(0, 4) > String(new Date().getFullYear() + 1) && { year: 'numeric' }) })
const when = (p: Place) => (isDue(p) ? 'now' : short(p.by))

/** `#organization/offices` shows every place side by side, `#organization/offices/<place>` one of them. */
export default function Offices({ region }: { region: string }) {
  const places = usePlaces()
  if (!places) return <Page title={region || 'Offices'}><span className="hx-spinner" /></Page>
  if (!region) return <Page title="Offices"><Board places={places} /></Page>
  const place = places.find((p) => keyOf(p.name) === keyOf(region))
    ?? { name: region, country: '', example: false, missing: 0, needed: 0, way: { found: 0, invited: 0, interviewed: 0, hired: 0 }, by: '', role: '', asks: [], milestones: [], planned: false }
  return (
    <Page title={place.name} meta={<span className="of-where">{place.country}</span>}>
      <Switch places={places} now={place} />
      {place.missing > 0 || place.needed > 0 ? <Busy key={place.name} p={place} /> : <Quiet key={place.name} p={place} />}
    </Page>
  )
}

// ---------- All places ----------

const LATER = 10

/** One column per month the people are needed in, the most urgent on the left and on top. */
function Board({ places }: { places: Place[] }) {
  const [all, setAll] = useState(false)
  const open = places.filter((p) => p.missing > 0 && p.planned).sort(byUrgency)
  const now = new Date()
  const months = [0, 1, 2, 3].map((i) => new Date(now.getFullYear(), now.getMonth() + i, 1))
  const monthOf = (p: Place) => {
    if (isDue(p)) return 0
    const d = new Date(p.by)
    return Math.min(4, (d.getFullYear() - now.getFullYear()) * 12 + d.getMonth() - now.getMonth())
  }
  const names = ['This month', ...months.slice(1).map((m) => m.toLocaleDateString('en-GB', { month: 'long' })), 'Later']
  const most = Math.max(1, ...open.map((p) => p.needed))
  const quiet = places.filter((p) => !p.example && p.missing === 0)
  return (
    <>
      <div className="of-board">
        {names.map((name, i) => {
          const list = open.filter((p) => monthOf(p) === i)
          const shown = i === 4 && !all ? list.slice(0, LATER) : list
          return (
            <section key={name} aria-label={name}>
              <h2>{name}<b>{list.reduce((n, p) => n + p.missing, 0)}</b><small>missing</small></h2>
              {shown.map((p) => (
                <a key={p.country + p.name} className="of-cell" data-row href={link(p.name)} data-live={!p.example || undefined}>
                  <span className="of-cell__name">{p.name}</span>
                  <b>{p.missing}</b>
                  <span className="of-cell__sub">{p.country}</span>
                  <span className="of-cell__when">{when(p)}</span>
                  <span className="of-cell__bar" style={{ width: `${(100 * p.needed) / most}%` }} title={`${p.way.hired} of ${p.needed} hired`}><i style={{ width: `${(100 * (p.needed - p.missing)) / p.needed}%` }} /></span>
                  {p.asks.length > 0 && <span className="of-cell__ask">Waiting for you</span>}
                </a>
              ))}
              {shown.length < list.length && <button type="button" className="hx-btn hx-btn--sm hx-btn--ghost" onClick={() => setAll(true)}>{list.length - shown.length} more</button>}
            </section>
          )
        })}
      </div>
      {quiet.length > 0 && <p className="of-quiet"><span>Nobody missing</span>{quiet.map((p) => <a key={p.name} className="hx-chip" href={link(p.name)}>{p.name}</a>)}</p>}
    </>
  )
}

/** The way to the other places: your own, then the most urgent ones. */
function Switch({ places, now }: { places: Place[]; now: Place }) {
  const own = places.filter((p) => !p.example)
  const urgent = places.filter((p) => p.example && p.missing > 0 && p.planned && !isDue(p)).sort(byUrgency).slice(0, 6)
  const list = [...own, ...urgent]
  if (!list.some((p) => p.name === now.name)) list.push(now)
  return (
    <nav className="of-switch" aria-label="Places">
      <a href="#organization/offices"><span><LayoutGrid size={16} />All places</span></a>
      {list.map((p) => <a key={p.country + p.name} href={link(p.name)} aria-current={p.name === now.name ? 'page' : undefined}><span>{p.name}</span>{p.missing > 0 && <b>{p.missing}</b>}</a>)}
    </nav>
  )
}

// ---------- One place where people are missing ----------

type Lage = { plan: { late: number } | null }
function useLate(p: Place) {
  const [plan, setPlan] = useState<Lage['plan'] | undefined>(undefined)
  const needs = useItems('needs'), decisions = useItems('decisions')
  useEffect(() => {
    if (p.example) return
    let stale = false
    fetch(`/api/auswertung/lage?region=${encodeURIComponent(p.name)}&role=${encodeURIComponent(p.role)}`).then((r) => r.ok ? r.json() : null)
      .then((x: Lage | null) => { if (!stale && x) setPlan(x.plan) }).catch(() => {})
    return () => { stale = true }
  }, [p.name, p.role, p.example, needs, decisions])
  return plan
}

function Busy({ p }: { p: Place }) {
  const plan = useLate(p)
  const late = plan?.late ?? 0
  const ask = p.asks.find((d) => d.kind === 'budget') ?? p.asks[0]
  return (
    <div className="of">
      <div className="of-top">
        <div className="of-head">
          <b>{p.missing}</b>
          <div>
            <p>{p.missing === 0 ? 'missing, everyone is hired' : `${p.missing === 1 ? 'person' : 'people'} missing`}</p>
            {p.missing > 0 && <p>{isDue(p) ? 'needed now' : `needed by ${day(p.by)}`}</p>}
            {p.missing > 0 && plan !== undefined && (
              <p className="of-verdict" data-tone={plan === null ? 'open' : late ? 'late' : 'ok'}>
                {plan === null ? 'No hiring plan chosen yet' : late ? `The chosen plan is ${late} ${late === 1 ? 'week' : 'weeks'} late` : 'The chosen plan is on time'}
              </p>
            )}
          </div>
        </div>
        {ask && (
          <aside className="of-ask">
            <small>Waiting for you</small>
            <p>{ask.question}</p>
            <div><a className="hx-btn hx-btn--primary" href={`#organization/decisions/${ask.id}`}><ArrowRight size={16} />Decide</a>
              {p.asks.length > 1 && <a href="#organization/decisions">{p.asks.length - 1} more</a>}</div>
          </aside>
        )}
      </div>
      {p.example ? <><Road p={p} agents={[]} now={0} selected="" select={() => {}} /><Milestones p={p} /></> : <Live p={p} />}
    </div>
  )
}

function Live({ p }: { p: Place }) {
  const { s, skew } = useOffice(p.name)
  const [selected, setSelected] = useState('')
  const [clockNow, setClock] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setClock(Date.now()), 5000); return () => clearInterval(t) }, [])
  const agents = s?.agents.filter((a) => !isManager(a.key)) ?? []
  const agent = agents.find((a) => a.key === selected)
  return (
    <>
      <Road p={p} agents={agents} now={clockNow / 1000 + skew.current} selected={selected} select={(k) => setSelected(k === selected ? '' : k)} />
      <div className="of-below" data-open={!!agent || undefined}>
        {s && <Lately list={s.recent} />}
        {agent && <Talk a={agent} region={p.name} close={() => setSelected('')} />}
      </div>
    </>
  )
}

const working = (a: Agent, now: number) => !!a.current || (!!a.last && now - a.last.at < 30)

/** One dot per person at each step, on one line; the rings at the end are the people still missing. */
function Road({ p, agents, now, selected, select }: { p: Place; agents: Agent[]; now: number; selected: string; select: (key: string) => void }) {
  return (
    <section className="hx-panel of-road" aria-label="From found to hired">
      {STEPS.map((step) => {
        const last = step === 'hired', count = last ? p.needed - p.missing : p.way[step]
        return (
          <div key={step} className="of-step" data-last={last || undefined}>
            <div className="of-dots" aria-hidden>
              {Array.from({ length: count }, (_, i) => <i key={i} />)}
              {last && Array.from({ length: p.missing }, (_, i) => <i key={`m${i}`} data-missing />)}
            </div>
            <div className="of-line"><i /></div>
            <p className="of-step__name"><b>{count}</b>{last && <span> of {p.needed}</span>} {STEP_NAME[step].toLowerCase()}</p>
            {agents.length > 0 && <div className="of-agents">
              {agents.filter((a) => AT[a.key] === step).map((a) => {
                const Icon = ICON[a.key] ?? Search, on = working(a, now)
                return (
                  <button key={a.key} type="button" className="of-agent" data-tone={TONE[a.key]} data-on={on || undefined} aria-pressed={selected === a.key}
                    aria-label={`${a.name}: ${a.title}`} title={`${a.name}: ${a.title}. Click to write to ${a.name}`} onClick={() => select(a.key)}>
                    <span className="of-agent__icon"><Icon size={on ? 18 : 14} /></span>
                    {on && <span className="of-agent__text"><b>{a.name}</b>{a.current && <span>{a.current.goal}</span>}</span>}
                  </button>
                )
              })}
            </div>}
          </div>
        )
      })}
    </section>
  )
}

function Talk({ a, region, close }: { a: Agent; region: string; close: () => void }) {
  return (
    <section className="hx-panel of-talk">
      <header className="hx-panel__header"><h2 className="hx-panel__title">{a.name}</h2><span className="hx-spacer" /><button type="button" className="hx-btn hx-btn--ghost" aria-label="Close" onClick={close}><X size={16} /></button></header>
      <div className="hx-panel__body">
        {a.dm ? <Dm agent={a} region={region} /> : <><p>{a.charter}</p><a className="hx-btn" href="#gespraech"><Video size={16} />Open interviews</a></>}
      </div>
    </section>
  )
}

/** Bookkeeping between agents, and everything that found or did nothing. */
const NOISE = /(?<![\d.,])0(?:\.00)?(?![\d.,])|nothing|Recalculated|Counted|^Setup|^Learned from|is off|feasibility|^Feasibility|^Digging|^Briefed|demo data|^Demo|^Cold start/i
/** The agents' own words, said for a reader: without brackets, and without the checker's internal verdicts. */
const plainly = (text: string) => text.startsWith('Follow-up') ? text : text.replace(/ \([^)]*\)/g, '')
  .replace(/^Checked (\d+) entr(?:y|ies).*/, (_, n) => `Checked ${n} ${n === '1' ? 'person' : 'people'}`)
  .replace(/^Talent memory: interview of (.+) read: no issues$/, 'Read the interview of $1')
  .replace(/Food-Rider/g, 'food rider')
  .replace(/^Input worked into the forecast: /, 'Forecast updated: ')
function Lately({ list }: { list: Activity[] }) {
  const plain = list.filter((a) => !NOISE.test(a.text)).map((a) => ({ ...a, text: plainly(a.text) })).filter((a) => a.text.length < 150)
  const seen = new Set<string>()
  const shown = entries(plain).filter((e) => { const t = e.before + e.strong + e.after; return !seen.has(t) && seen.add(t) }).slice(0, 7)
  if (!shown.length) return null
  return (
    <section className="of-lately">
      <h2>Latest here</h2>
      <ul>{shown.map((e) => <li key={e.id}><time>{clock(e.at)}</time><span>{e.before}{e.strong && <b>{e.strong}</b>}{e.after}</span><span className="hx-num">{e.cost > 0 && euro(e.cost)}</span></li>)}</ul>
    </section>
  )
}

function Milestones({ p }: { p: Place }) {
  if (!p.milestones.length) return null
  return (
    <section className="of-lately">
      <h2>Opening {p.name}</h2>
      <ol className="of-miles">{p.milestones.map((m) => <li key={m.name} data-done={m.done || undefined}><i />{m.name}<small>{day(m.date)}</small></li>)}</ol>
    </section>
  )
}

// ---------- A place with nothing planned ----------

function Quiet({ p }: { p: Place }) {
  const budget = useItems('budgets').find((b) => keyOf(b.region) === keyOf(p.name))
  const known = useItems('talents').filter((t) => keyOf(t.region) === keyOf(p.name))
  const signals = useItems('signals').filter((x) => keyOf(x.region) === keyOf(p.name))
  const [count, setCount] = useState('')
  const [start, setStart] = useState('')
  const act = useAction()
  const facts = [
    known.length > 0 && { n: String(known.length), text: `${known.length === 1 ? 'person' : 'people'} we know from earlier`, example: known.every((t) => t.demo) },
    signals.length > 0 && { n: String(signals.length), text: 'facts about the job market', example: false },
    budget && { n: euro(budget.monthly_eur), text: 'a month the agents may spend without asking', example: false },
  ].filter((x) => !!x)
  return (
    <div className="of">
      <p className="of-none">Nobody is missing here</p>
      {facts.length > 0 && <ul className="of-facts">{facts.map((f) => <li key={f.text}><b>{f.n}</b><span>{f.text}</span></li>)}</ul>}
      <form className="of-plan" onSubmit={(e) => { e.preventDefault(); act.run('plan', () => add('plans', { text: `We need ${count} more riders in ${p.name}`, region: p.name, role: 'Food-Rider', start })) }}>
        <label className="hx-field"><span className="hx-label">Riders needed</span><input className="hx-input" type="number" min={1} max={200} required value={count} onChange={(e) => setCount(e.target.value)} /></label>
        <label className="hx-field"><span className="hx-label">From</span><input className="hx-input" type="date" required value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <button className="hx-btn hx-btn--primary" disabled={act.busy === 'plan'}>{act.busy === 'plan' ? <span className="hx-spinner" /> : <CalendarPlus size={16} />}Plan {p.name}</button>
        <ActionError error={act.error} />
      </form>
    </div>
  )
}
