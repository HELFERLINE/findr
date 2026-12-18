import { useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { CalendarPlus, ChevronDown, ChevronRight, Pause, Play } from 'lucide-react'
import type { Map as BaseMap } from 'maplibre-gl'
import { useItems } from '../../api'
import { still } from '../../motion'
import { Badge } from '../../ui'
import { ActionError, postJson, useAction } from '../useAction'
import LiveMap from './LiveMap'
import { eur } from './data'
import { CANDIDATES, COUNTRIES, loadLive, PLANS, STAGE_NAME, STAGES, TODAY, type Country, type Market, type Milestone, type Stage } from '../../data/europe'
import { SHAPES } from '../../data/europeShapes'
import { inRegion, REGIONS, type Region } from '../../data/world'
import './expansion.css'

const date = (d: string, year = true) => (d ? new Date(`${d}T12:00:00Z`).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: year ? 'numeric' : undefined }) : '–')
/** Months since year 0, so the launches can be counted through. */
const monthOf = (d: string) => Number(d.slice(0, 4)) * 12 + Number(d.slice(5, 7)) - 1
const monthName = (n: number, month: 'long' | 'short' = 'long') => new Date(Date.UTC(Math.floor(n / 12), n % 12, 15)).toLocaleDateString('en-GB', { month, year: month === 'long' ? 'numeric' : '2-digit' })
const NOW = monthOf(TODAY)
const people = (n: number) => `${n} ${n === 1 ? 'person' : 'people'}`

/** A market as this page asks about it: when it opens, how many people it has and how many are missing. */
type Place = { m: Market; c: Country; opens: string; days: number; month: number; hired: number; missing: number; needed: number; live: boolean }
type Staffing = { region: string; hired: number; open: number }

function placesOf(countries: Country[], staffing: Staffing[]): Place[] {
  return countries.filter((c) => c.status !== 'not_planned').flatMap((c) => c.markets.flatMap((m) => {
    const opens = m.milestones.find((x) => x.name === 'Go-live')?.date
    if (!opens) return []
    const need = staffing.find((s) => s.region === m.city)
    const hired = need?.hired ?? m.hired, missing = need?.open ?? m.open_roles
    const days = Math.round((Date.parse(opens) - Date.parse(TODAY)) / 864e5)
    return [{ m, c, opens, days, month: monthOf(opens), hired, missing, needed: hired + missing, live: !!need || !!m.live?.includes('open_roles') }]
  }))
}

/** What opens next comes first; places that are already open follow, the ones with most people missing first. */
const urgent = (a: Place, b: Place) => Number(a.days <= 0) - Number(b.days <= 0) || (a.days > 0 ? Number(!a.missing) - Number(!b.missing) || a.days - b.days : b.missing - a.missing) || b.missing - a.missing

function when(days: number) {
  const n = days < 14 ? days : days < 70 ? Math.round(days / 7) : Math.round(days / 30.4), unit = days < 14 ? 'day' : days < 70 ? 'week' : 'month'
  return `in ${n} ${unit}${n === 1 ? '' : 's'}`
}

/** The corners of what opens within a year, so the map shows those places and not the ocean around them. */
function frameOf(list: Place[]): [number, number][] {
  const soon = list.filter((p) => p.days > 0 && p.days <= 365), of = (soon.length ? soon : list).map((p) => p.m.ll)
  const lat = of.map((p) => p[0]), lon = of.map((p) => p[1])
  // LiveMap keeps more than half of its height free for the office pins of the Dashboard. There are none here, so a tighter frame fills it.
  const tight = ([lo, hi]: [number, number], by: number) => { const mid = (lo + hi) / 2, half = Math.max(.6, ((hi - lo) / 2) * by); return [mid - half, mid + half] }
  const [s, n] = tight([Math.min(...lat), Math.max(...lat)], .62), [w, e] = tight([Math.min(...lon), Math.max(...lon)], .8)
  return [[s, w], [n, e]]
}

/** Dashboard → Expansion: where do we go next, and will we have the people there in time? */
export default function Expansion() {
  const [region, setRegion] = useState<Region>('europe')
  const [sel, setSel] = useState<string | null>(null)
  const [version, setVersion] = useState(0)
  const [staffing, setStaffing] = useState<Staffing[]>([])
  const needs = useItems('needs'), candidates = useItems('candidates')
  const reload = () => loadLive().then((ok) => ok && setVersion((v) => v + 1))
  useEffect(() => {
    reload()
    fetch('/api/auswertung/bedarf').then((r) => (r.ok ? r.json() : [])).then(setStaffing).catch(() => {})
  }, [needs, candidates])
  const all = useMemo(() => placesOf(COUNTRIES.filter((c) => inRegion(c.code, region)), staffing).toSorted(urgent), [region, staffing, version]) // eslint-disable-line react-hooks/exhaustive-deps
  const next = all.filter((p) => p.days > 0)
  const top = next.filter((p) => p.missing > 0).slice(0, 3)

  const last = Math.max(NOW + 3, ...next.map((p) => p.month))
  const [until, setUntil] = useState(() => (still() ? NOW + 3 : NOW))
  const [stop, setStop] = useState<number | null>(() => (still() ? null : NOW + 3))
  const month = Math.min(until, last)
  useEffect(() => {
    if (stop === null) return
    if (month >= Math.min(stop, last)) return setStop(null)
    const t = setTimeout(() => setUntil(month + 1), 420)
    return () => clearTimeout(t)
  }, [stop, month, last])
  const play = () => { if (stop !== null) return setStop(null); if (month >= last) setUntil(NOW); setStop(last) }

  const map = useRef<BaseMap | null>(null)
  const frame = useMemo(() => frameOf(all), [all])
  const [home, setHome] = useState(0)  // counts up whenever the map should show the whole region again
  const pick = (id: string) => {
    if (id === sel) { setSel(null); return setHome(home + 1) }
    const p = all.find((x) => x.m.id === id)!
    setSel(id)
    if (p.month > month) { setStop(null); setUntil(p.month) }
    map.current?.flyTo({ center: [p.m.ll[1], p.m.ll[0]], zoom: 6.2, duration: still() ? 0 : 1100 })
  }
  const go = (r: Region) => { setRegion(r); setSel(null); setHome(home + 1) }
  const opening = next.filter((p) => p.month <= month)

  return (
    <div className="xp">
      <div className="xp-bar">
        <div className="xp-chips">{REGIONS.map((r) => <button key={r.id} className="hx-chip" aria-pressed={region === r.id} onClick={() => go(r.id)}>{r.name}</button>)}</div>
      </div>
      <div className="xp-next">
        {top.map((p) => (
          <div key={p.m.id} className="xp-find" data-on={sel === p.m.id || undefined}>
            <button onClick={() => pick(p.m.id)}>
              <b>{p.m.city} opens {when(p.days)}</b>
              <span><strong>{p.missing}</strong> of {people(p.needed)} missing</span>
              <Staffed p={p} />
            </button>
            {p.m.plan && <LiveLink />}
          </div>
        ))}
        {top.length === 0 && <p className="hx-ink-2">Nothing opens here without its people.</p>}
      </div>
      <div className="xp-map">
        <LiveMap height={470} dark only controls scrollZoom="cooperative" extra={frame} refit={String(home)} onMap={(m) => { map.current = m; if (m) quiet(m) }}
          overlay={(at, zoom) => <Places at={at} zoom={zoom} size={map.current?.getContainer()} list={all} first={top} month={month} sel={sel} onPick={pick} />} />
        <div className="xp-legend">
          <span><Pie r={5} share={0} /><Pie r={9} share={0} />People missing</span>
          <span><Pie r={8} share={.6} />Already hired</span>
          <span><i />Open</span>
        </div>
      </div>
      <div className="xp-time">
        <button className="hx-btn hx-btn--icon" aria-label={stop !== null ? 'Pause' : 'Play the launches'} title={stop !== null ? 'Pause' : 'Play the launches'} onClick={play}>{stop !== null ? <Pause size={18} /> : <Play size={18} />}</button>
        <p>Opening by <b>{monthName(month)}</b><span><b>{opening.length}</b> {opening.length === 1 ? 'city' : 'cities'}, <b>{opening.reduce((n, p) => n + p.missing, 0)}</b> people missing</span></p>
        <Months list={next} last={last} month={month} onMonth={(n) => { setStop(null); setUntil(n) }} />
      </div>
      <Table key={region} list={all} sel={sel} onPick={pick} onPlanned={reload} />
    </div>
  )
}

/** Our own names are the content here, so the base map shows none of its own. */
function quiet(m: BaseMap) {
  m.on('styledata', () => {
    for (const l of m.getStyle()?.layers ?? []) if (l.type === 'symbol' && m.getLayoutProperty(l.id, 'visibility') !== 'none') m.setLayoutProperty(l.id, 'visibility', 'none')
  })
}

const LiveLink = () => <a className="xp-live" href="#auswertung" title="Open the forecast for this place">Forecast<ChevronRight size={14} /></a>

const Staffed = ({ p }: { p: Place }) => <span className="xp-staffed" role="img" aria-label={`${p.hired} of ${p.needed} hired`}><i style={{ width: `${p.needed ? (100 * p.hired) / p.needed : 0}%` }} /></span>

/** Size: how many are missing. The filled part: how many of the needed people are hired. */
const radius = (missing: number) => 5 + 2.6 * Math.sqrt(missing)
function slice(r: number, share: number) {
  if (share >= 1) return `M0,${-r}A${r},${r} 0 1 1 -.01,${-r}Z`
  const a = 2 * Math.PI * share
  return `M0,0V${-r}A${r},${r} 0 ${share > .5 ? 1 : 0} 1 ${(r * Math.sin(a)).toFixed(2)},${(-r * Math.cos(a)).toFixed(2)}Z`
}
const Pie = ({ r, share }: { r: number; share: number }) => (
  <svg width={2 * r + 2} height={2 * r + 2} viewBox={`${-r - 1} ${-r - 1} ${2 * r + 2} ${2 * r + 2}`} aria-hidden="true"><circle className="xp-miss" r={r} />{share > 0 && <path className="xp-has" d={slice(r, share)} />}</svg>
)

type Box = [number, number, number, number]
const hit = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]

/** Each place comes up in the month it opens. A name is drawn only where it touches no other name or place; zooming in makes room for more. */
function Places({ at, zoom, size, list, first, month, sel, onPick }: { at: (ll: [number, number]) => { left: number; top: number }; zoom: number; size?: HTMLElement; list: Place[]; first: Place[]; month: number; sel: string | null; onPick: (id: string) => void }) {
  const far = Math.min(1, Math.max(.5, zoom / 5)), width = size?.clientWidth ?? Infinity, height = size?.clientHeight ?? Infinity
  const shown = list.map((p) => ({ p, ...at(p.m.ll), lit: p.days > 0 && p.month <= month, r: p.days > 0 ? radius(p.missing) * far : 3.5 }))
  const lit = shown.filter((x) => x.lit || x.p.m.id === sel)
  const rank = (p: Place) => (p.m.id === sel ? 0 : first.includes(p) ? 1 : 2)
  const taken: Box[] = [[0, height - 48, 340, height], [width - 360, height - 36, width, height], [width - 104, 0, width, 106]]  // legend, map credits, zoom buttons
  const names = new Map<string, number>()
  for (const x of lit.toSorted((a, b) => rank(a.p) - rank(b.p) || a.p.days - b.p.days)) {
    const w = Math.max(x.p.m.city.length * 8, 70)
    for (const side of [1, -1]) {
      const near = x.left + side * (x.r + 6), b: Box = [side > 0 ? near : near - w, x.top - 16, side > 0 ? near + w : near, x.top + 18]
      if (b[0] < 4 || b[2] > width - 4 || b[1] < 4 || b[3] > height - 4) continue
      if (taken.some((t) => hit(t, b)) || lit.some((o) => o !== x && hit([o.left - o.r, o.top - o.r, o.left + o.r, o.top + o.r], b))) continue
      taken.push(b)
      names.set(x.p.m.id, side)
      break
    }
  }
  const lands = new Set(lit.map((x) => x.p.c.code))
  return (
    <svg className="xp-shapes" width="100%" height="100%">
      {COUNTRIES.filter((c) => lands.has(c.code)).map((c) => (
        <path key={c.code} className="xp-land" d={(SHAPES[c.code] ?? []).map((ring) => 'M' + ring.map(([lon, lat]) => { const q = at([lat, lon]); return `${q.left.toFixed(1)},${q.top.toFixed(1)}` }).join('L') + 'Z').join('')} />
      ))}
      {shown.toSorted((a, b) => Number(a.lit) - Number(b.lit) || b.r - a.r).map(({ p, left, top, lit: on, r }) => {
        const side = names.get(p.m.id)
        return (
          <g key={p.m.id} className="xp-place" data-lit={on || undefined} data-open={p.days <= 0 || undefined} data-live={(p.live && p.days > 0) || undefined} data-on={sel === p.m.id || undefined} transform={`translate(${left.toFixed(1)},${top.toFixed(1)})`} onClick={() => onPick(p.m.id)}>
            <g className="xp-mark">
              <circle className="xp-miss" r={r} />
              {p.days > 0 && p.hired > 0 && <path className="xp-has" d={slice(r, p.hired / p.needed)} />}
            </g>
            {side && <text x={side * (r + 6)} y={-2} textAnchor={side > 0 ? 'start' : 'end'}>{p.m.city}<tspan x={side * (r + 6)} dy={14}>{p.days > 0 ? date(p.opens, p.opens.slice(0, 4) !== '2027') : 'Open'}</tspan></text>}
            <title>{`${p.m.city}: ${p.days > 0 ? `opens ${date(p.opens)}` : `open since ${date(p.opens)}`}, ${p.hired} of ${p.needed} hired, ${p.missing} missing`}</title>
          </g>
        )
      })}
    </svg>
  )
}

/** One bar per month: how many people are missing for what opens then. Dragging across it moves the map. */
function Months({ list, last, month, onMonth }: { list: Place[]; last: number; month: number; onMonth: (n: number) => void }) {
  const months = Array.from({ length: last - NOW + 1 }, (_, i) => NOW + i)
  const missing = months.map((n) => list.filter((p) => p.month === n).reduce((s, p) => s + p.missing, 0))
  const most = Math.max(1, ...missing)
  return (
    <div className="xp-months">
      {months.map((n, i) => (
        <span key={n} data-lit={n <= month || undefined} data-now={n === month || undefined}>
          <i style={{ height: `${missing[i] ? Math.max(6, (100 * missing[i]) / most) : 0}%` }} />
          {i === 0 ? <small>Today</small> : i % 3 === 0 && <small>{monthName(n, 'short')}</small>}
        </span>
      ))}
      <input type="range" min={NOW} max={last} value={month} aria-label="Opening by" aria-valuetext={monthName(month)} onChange={(e) => onMonth(Number(e.target.value))} />
    </div>
  )
}

const ROWS = 10
function Table({ list, sel, onPick, onPlanned }: { list: Place[]; sel: string | null; onPick: (id: string) => void; onPlanned: () => void }) {
  const [every, setEvery] = useState(false)
  const rows = every ? list : list.filter((p, i) => i < ROWS || p.m.id === sel)
  return (
    <div className="hx-panel clip">
      <table className="hx-table xp-table">
        <thead><tr><th>Place</th><th>Opens</th><th>Hired</th><th className="hx-num">Missing</th></tr></thead>
        <tbody>
          {rows.flatMap((p) => {
            const on = sel === p.m.id
            return [
              <tr key={p.m.id} data-on={on || undefined} aria-expanded={on} onClick={() => onPick(p.m.id)}>
                <td><span className="hx-row">{on ? <ChevronDown size={16} /> : <ChevronRight size={16} />}<span className="strong">{p.m.city}</span><span className="hx-ink-2">{p.c.name}</span>{p.m.plan && <span onClick={(e) => e.stopPropagation()}><LiveLink /></span>}</span></td>
                <td>{p.days > 0 ? <>{date(p.opens)} <span className="hx-ink-2">{when(p.days)}</span></> : <span className="hx-ink-2">Open since {date(p.opens)}</span>}</td>
                <td>{p.needed > 0 ? <span className="xp-cell"><Staffed p={p} />{p.hired} of {p.needed}</span> : <span className="hx-ink-2">nobody needed yet</span>}</td>
                <td className="hx-num"><b>{p.missing}</b></td>
              </tr>,
              on && <tr key={`${p.m.id}-more`} className="xp-more"><td colSpan={4}><Detail p={p} onPlanned={onPlanned} /></td></tr>,
            ]
          })}
        </tbody>
      </table>
      {list.length > rows.length && <button className="hx-btn hx-btn--ghost xp-all" onClick={() => setEvery(true)}>Show all {list.length} places</button>}
    </div>
  )
}

/** Everything else about a place, only for whoever opens its row. */
function Detail({ p: { m, c, hired }, onPlanned }: { p: Place; onPlanned: () => void }) {
  const plan = PLANS.find((x) => x.country === c.code)
  const list = CANDIDATES.filter((x) => x.country === c.code && x.market === m.city).toSorted((a, b) => b.date.localeCompare(a.date))
  return (
    <div className="xp-detail">
      <section><h3>Steps</h3><Milestones list={m.milestones.map((x) => (x.name === 'First 10 people hired' ? { ...x, done: hired >= 10 } : x))} /></section>
      <section><h3>Candidates</h3>{list.length ? <><Pipeline list={list} /><People key={m.id} list={list} /></> : <p className="hx-ink-2">No candidates yet.</p>}</section>
      <section>
        <h3>{c.name}</h3>
        <dl className="hx-kv">
          <dt>Owner</dt><dd>{c.owner}</dd>
          {c.revenue_eur > 0 && <><dt>Revenue per month</dt><dd>{eur(c.revenue_eur)}</dd></>}
          {plan && plan.budget_eur > 0 && <><dt>Budget</dt><dd>{eur(plan.spent_eur)} of {eur(plan.budget_eur)} spent</dd></>}
        </dl>
        {plan && plan.risks.length > 0 && <ul className="mg-list">{plan.risks.map((r) => <li key={r}>{r}</li>)}</ul>}
      </section>
      <section><h3>Plan this market</h3><PlanThis key={m.id} c={c} m={m} onPlanned={onPlanned} /></section>
    </div>
  )
}

const TONE: Record<Stage, string> = { sourced: 'violet', screening: 'info', interview: 'teal', offer: 'warning', hired: 'ok', rejected: '' }
function People({ list }: { list: typeof CANDIDATES }) {
  const [n, setN] = useState(0)
  return (
    <>
      {n > 0 && <ul className="xp-people">{list.slice(0, n).map((x) => <li key={x.id}><b>{x.name}</b><span className="hx-ink-2">{x.role}</span><Badge tone={TONE[x.stage]}>{STAGE_NAME[x.stage]}</Badge></li>)}</ul>}
      {list.length > n && <button className="hx-btn hx-btn--sm hx-btn--ghost" onClick={() => setN(n + 20)}>{n ? 'Show more' : `Show ${people(list.length)}`}</button>}
    </>
  )
}

function Milestones({ list }: { list: Milestone[] }) {
  const next = list.find((m) => !m.done)
  return (
    <ol className="xp-steps">
      {list.map((m) => (
        <li key={m.name} data-done={m.done || undefined} data-next={m === next || undefined} data-late={(!m.done && m.date < TODAY) || undefined}>
          <span>{m.name}</span><span className="hx-ink-2">{date(m.date)}{!m.done && m.date < TODAY ? ', late' : ''}</span>
        </li>
      ))}
    </ol>
  )
}

/** Candidates per stage as bars, the funnel of one country, one market or all of Europe. */
function Pipeline({ list }: { list: typeof CANDIDATES }) {
  const max = Math.max(1, ...STAGES.map((s) => list.filter((c) => c.stage === s).length))
  return (
    <div className="xp-pipe">
      {STAGES.map((s) => {
        const n = list.filter((c) => c.stage === s).length
        return <div key={s} data-stage={s}><span>{STAGE_NAME[s]}</span><span className="xp-pipe__bar"><i style={{ width: `${(100 * n) / max}%` }} /></span><span className="hx-num">{n}</span></div>
      })}
    </div>
  )
}

/** Plan a market: a plan for the forecast, a monthly budget, and optionally a Search cold start. */
function PlanThis({ c, m, onPlanned }: { c: Country; m: Market; onPlanned: () => void }) {
  const [city, setCity] = useState(m.city)
  const [role, setRole] = useState('Food rider')
  const [start, setStart] = useState(m.milestones.find((x) => x.name === 'Go-live')?.date ?? c.launch)
  const [budget, setBudget] = useState('')
  const [kaltstart, setKaltstart] = useState(false)
  const [done, setDone] = useState(false)
  const act = useAction()
  const submit = (e: FormEvent) => {
    e.preventDefault()
    act.run('plan', async () => {
      await postJson('/api/management/expansion/plan', { country: c.code, city, role, start, budget: Number(budget) || 0, kaltstart })
      setDone(true)
      onPlanned()
    })
  }
  if (done) return <p className="hx-ink-2">Planned. The forecast works out the people and the budget; the question lands in Decisions.</p>
  return (
    <form className="hx-stack" onSubmit={submit}>
      <div className="mg-pair">
        <label className="hx-field"><span className="hx-label">City</span><input className="hx-input" required value={city} onChange={(e) => setCity(e.target.value)} /></label>
        <label className="hx-field"><span className="hx-label">Role</span><input className="hx-input" required value={role} onChange={(e) => setRole(e.target.value)} /></label>
      </div>
      <div className="mg-pair">
        <label className="hx-field"><span className="hx-label">From</span><input className="hx-input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="hx-field"><span className="hx-label">Euro per month <span className="hx-label__optional">optional</span></span><input className="hx-input" type="number" min={0} step={500} value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
      </div>
      <label className="hx-row"><input type="checkbox" checked={kaltstart} onChange={(e) => setKaltstart(e.target.checked)} />Let Search start right away (cold start)</label>
      <div className="hx-row"><ActionError error={act.error} /><span className="hx-spacer" />
        <button className="hx-btn hx-btn--primary" disabled={act.busy === 'plan'}>{act.busy === 'plan' ? <span className="hx-spinner" /> : <CalendarPlus size={16} />}Plan this market</button></div>
    </form>
  )
}
