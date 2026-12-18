import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { Activity, Banknote, CalendarDays, CloudRain, GraduationCap, Minus, Plus, RotateCcw, Snowflake, Sun, Ticket, type LucideIcon } from 'lucide-react'
import { still } from '../motion'
import { Leute } from './AuswertungLeute'
import { Ask, percent } from './AuswertungRechnung'
import { date, Tip, type Driver, type Situation } from './AuswertungTeile'
import { useKeys } from '../keys'

const [TOP, BOTTOM] = [26, 26]
const ICONS: [RegExp, LucideIcon][] = [[/rain/i, CloudRain], [/cold|winter|dark/i, Snowflake], [/heat|warm|summer/i, Sun], [/school|semester/i, GraduationCap], [/pay/i, Banknote], [/event/i, Ticket], [/holiday|christmas/i, CalendarDays]]

/** Zahlen gleiten zu ihrem neuen Wert. Ändert sich die Länge, springen sie. */
function useGlide(target: number[]) {
  const [shown, setShown] = useState(target)
  const now = useRef(target)
  const key = target.join()
  useEffect(() => {
    const from = now.current
    const put = (v: number[]) => { now.current = v; setShown(v) }
    if (still() || from.length !== target.length) return put(target)
    let frame = 0
    const began = performance.now()
    const step = (t: number) => {
      const k = Math.min(1, Math.max(0, (t - began) / 420))
      const ease = 1 - (1 - k) ** 3
      put(target.map((v, i) => from[i] + (v - from[i]) * ease))
      if (k < 1) frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [key]) // eslint-disable-line react-hooks/exhaustive-deps
  return shown.length === target.length ? shown : target
}

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const watch = new ResizeObserver(([e]) => setWidth(e.contentRect.width))
    watch.observe(ref.current!)
    return () => watch.disconnect()
  }, [])
  return [ref, width] as const
}

/** Nachfrage über die Zeit gegen das, was das Team schafft. Der Zeiger wählt die Woche, Ursachen und Team lassen sich ausprobieren. Gespeichert wird nichts. */
export function Kurve({ s, before, how }: { s: Situation; before?: Situation; how: () => void }) {
  const [at, setAt] = useState<number | null>(null)
  const [tried, setTried] = useState<number | null>(null)
  const [flipped, setFlipped] = useState<string[]>([])
  const [other, setOther] = useState<Situation['forecast'] | null>(null)
  const [plot, width] = useWidth()

  const wish = before ? '' : flipped.join()
  useEffect(() => {
    if (!wish) return setOther(null)
    let stale = false
    fetch(`/api/auswertung/lage?${new URLSearchParams({ region: s.region, role: s.role, flipped: wish })}`).then((r) => r.json()).then((n: Situation) => stale || setOther(n.forecast)).catch(() => stale || setFlipped([]))
    return () => { stale = true }
  }, [wish, s])

  const HEIGHT = width > 1150 ? 410 : 330
  const team = tried ?? s.available
  const forecast = wish && other?.length === s.forecast.length ? other : s.forecast
  const split = s.history.length
  const all = [...s.history.map((p) => ({ ...p, margin: 0 })), ...forecast]
  const start = all.findIndex((p) => p.week >= s.start)
  const i = Math.min(at ?? start, all.length - 1)
  const hit = all[i]
  const moved = tried !== null || !!wish
  const reset = () => { setTried(null); setFlipped([]) }

  const highest = Math.max(...s.forecast.map((p) => p.jobs + p.margin), ...s.history.map((p) => p.jobs), s.available * s.jobs_per_person)
  const max = Math.ceil((Math.max(highest * 1.12, ...forecast.map((p) => p.jobs + p.margin))) / 10) * 10
  const most = Math.floor(max / s.jobs_per_person)
  const resize = (n: number) => setTried(Math.max(0, Math.min(most, n)) === s.available ? null : Math.max(0, Math.min(most, n)))
  useKeys({ '+': () => resize(team + 1), '-': () => resize(team - 1), r: moved && reset })

  const glide = useGlide([team * s.jobs_per_person, ...all.map((p) => p.jobs), ...all.map((p) => p.margin)])
  const can = glide[0]
  const jobs = glide.slice(1, 1 + all.length)
  const margin = glide.slice(1 + all.length)

  const step = width / all.length
  const roomy = width > 480
  const x = (n: number) => (n + 0.5) * step
  const y = (v: number) => TOP + (1 - v / max) * (HEIGHT - TOP - BOTTOM)
  const line = (from: number, to: number) => jobs.slice(from, to).map((v, n) => `${n ? 'L' : 'M'}${x(from + n)} ${y(v)}`).join('')
  const under = (from: number, to: number) => `${line(from, to)}L${x(to - 1)} ${y(0)}L${x(from)} ${y(0)}Z`
  const tail = jobs.map((_, n) => n).slice(split - 1)
  const band = `${tail.map((n, k) => `${k ? 'L' : 'M'}${x(n)} ${y(jobs[n] + margin[n])}`).join('')}${[...tail].reverse().map((n) => `L${x(n)} ${y(jobs[n] - margin[n])}`).join('')}Z`
  const ghost = before?.forecast.flatMap((p) => { const n = all.findIndex((q) => q.week === p.week); return n < 0 ? [] : [`${x(n)} ${y(p.jobs)}`] }) ?? []

  // ab wann es durchgehend zu wenige sind
  const enough = all.findLastIndex((p) => p.by_trend <= team)
  const since = enough + 1
  const short = Math.max(0, hit.required - team)
  const lacking = Math.max(0, hit.by_trend - team)  // was das Management darüber hinaus will, steht nicht in der Kurve

  const week = (e: PointerEvent) => Math.max(0, Math.min(all.length - 1, Math.floor((e.clientX - plot.current!.getBoundingClientRect().left) / step)))
  const people = (e: PointerEvent) => Math.round(((1 - (e.clientY - plot.current!.getBoundingClientRect().top - TOP) / (HEIGHT - TOP - BOTTOM)) * max) / s.jobs_per_person)
  const walk = (e: KeyboardEvent) => {
    const by = { ArrowLeft: -1, ArrowRight: 1 }[e.key]
    if (by) { e.preventDefault(); setAt(Math.max(0, Math.min(all.length - 1, i + by))) }
  }
  const turn = (e: KeyboardEvent) => {
    const by = { ArrowUp: 1, ArrowRight: 1, ArrowDown: -1, ArrowLeft: -1 }[e.key]
    if (by) { e.preventDefault(); e.stopPropagation(); resize(team + by) }
  }

  const resting = at === null && !moved
  const here: Situation = resting ? s : { ...s, jobs: Math.round(hit.jobs), by_trend: hit.by_trend, required: hit.required, available: team, hired: tried === null ? s.hired : 0, missing: short, peak: null }
  const when = at === null ? undefined : i < split ? `in the week of ${date(hit.week)}, measured` : `in the week of ${date(hit.week)}`
  const range = i < split ? '' : `, likely ${Math.round(hit.jobs - hit.margin)} to ${Math.round(hit.jobs + hit.margin)}`
  const lanes = s.drivers.filter((d) => d.some || d.weeks.length)

  return (
    <section className="hx-panel aw-curve" aria-label="Demand and team">
      <Leute s={here} before={resting ? before : undefined} how={how} when={when} trying={tried !== null} />
      <div className="aw-curve__bar">
        <h2 className="hx-panel__title">{s.unit[0].toUpperCase() + s.unit.slice(1)} per week</h2>
        <span className="hx-spacer" />
        <span className="aw-curve__undo" data-on={moved || undefined}><Tip k="r" text="Back to your real team and the forecast as it is."><button className="hx-btn hx-btn--ghost" disabled={!moved} onClick={reset}><RotateCcw size={16} />Reset</button></Tip></span>
        <span className="aw-stepper" role="group" aria-label="Team size">
          <Tip k="-" text="One person less. Only tries it out, nothing is saved."><button className="hx-btn hx-btn--icon" aria-label="One person less" disabled={team <= 0} onClick={() => resize(team - 1)}><Minus size={16} /></button></Tip>
          <b>{team} people</b>
          <Tip k="+" text="One person more. Only tries it out, nothing is saved."><button className="hx-btn hx-btn--icon" aria-label="One person more" disabled={team >= most} onClick={() => resize(team + 1)}><Plus size={16} /></button></Tip>
        </span>
      </div>
      <div className="aw-curve__grid">
        <div className="aw-curve__y" aria-hidden>{[max, max / 2, 0].map((v) => <span key={v} style={{ top: y(v) }}>{v}</span>)}<b>What affects demand</b></div>
        <div ref={plot} className="aw-curve__plot" style={{ height: HEIGHT }} tabIndex={0} role="slider" aria-label="Week" aria-valuemin={0} aria-valuemax={all.length - 1} aria-valuenow={i}
          aria-valuetext={`Week of ${date(hit.week)}: ${Math.round(hit.jobs)} ${s.unit}${range}, ${short} people missing`}
          onKeyDown={walk} onBlur={() => setAt(null)} onPointerMove={(e) => setAt(week(e))} onPointerLeave={() => setAt(null)}>
          {width > 0 && (
            <svg width={width} height={HEIGHT} aria-hidden>
              <defs><clipPath id="aw-over"><rect x={0} y={0} width={width} height={Math.max(0, y(can))} /></clipPath></defs>
              {[0, max / 2, max].map((v) => <line key={v} className="grid" x1={0} x2={width} y1={y(v)} y2={y(v)} />)}
              <rect className="week" x={i * step} width={step} y={TOP} height={HEIGHT - TOP - BOTTOM} />
              <path className="band" d={band} />
              <g clipPath="url(#aw-over)"><path className="gap was" d={under(0, split)} /><path className="gap" d={under(split - 1, all.length)} /></g>
              <line className="today" x1={x(split - 1)} x2={x(split - 1)} y1={TOP} y2={y(0)} />
              <line className="start" x1={x(start)} x2={x(start)} y1={TOP} y2={y(0)} />
              {ghost.length > 1 && <path className="ghost" d={`M${ghost.join('L')}`} />}
              <path className="line" d={line(0, split)} /><path className="line next" d={line(split - 1, all.length)} />
              {jobs.slice(0, split).map((v, n) => <circle key={n} className="seen" cx={x(n)} cy={y(v)} r={2.5} />)}
              <line className="can" x1={0} x2={width} y1={y(can)} y2={y(can)} />
              {jobs[i] > can && <line className="lack" x1={x(i)} x2={x(i)} y1={y(can)} y2={y(jobs[i])} />}
              {lacking > 0 && y(can) - y(jobs[i]) > 22 && <text className="lacking" x={x(i) + (i > all.length - 4 ? -9 : 9)} textAnchor={i > all.length - 4 ? 'end' : 'start'} y={(y(can) + y(jobs[i])) / 2 + 5}>{lacking} missing{short > lacking && roomy && ' for more orders'}</text>}
              <circle className="dot" cx={x(i)} cy={y(jobs[i])} r={5.5} />
              {roomy && <><text x={x(0)} y={14}>Measured</text><text x={width} y={14} textAnchor="end">Forecast</text></>}<text x={x(split - 1)} y={14} textAnchor={roomy ? 'middle' : 'end'}>Today</text>
              <text x={x(start)} y={14} textAnchor={roomy ? 'middle' : 'start'}>Start{roomy && ` ${date(s.start)}`}</text>
              {all.map((p, n) => n % (roomy ? 4 : 10) === 0 && n < all.length - 1 && <text key={p.week} x={x(n)} y={HEIGHT - 8} textAnchor={n ? 'middle' : 'start'} dx={n ? 0 : -step / 2}>{date(p.week)}</text>)}
              <text className="cant" x={8} y={y(can) - 9}>{`${roomy ? (team === s.available ? 'Your team of' : 'A team of') : 'Team of'} ${team} can do ${team * s.jobs_per_person}`}</text>
              {roomy && since > 0 && since < all.length && <g><circle className="cross" cx={x(since)} cy={y(can)} r={4} /><text className="since" x={x(since) + 4} y={y(can) + 20}>{since < split ? 'Too few people since' : 'Too few people from'} {date(all[since].week)}</text></g>}
              <g className="value" transform={`translate(${Math.max(60, Math.min(width - 60, x(i)))} ${Math.max(TOP + 12, y(jobs[i] + margin[i]) - 14)})`}><text textAnchor="middle"><tspan>{Math.round(hit.jobs)}</tspan>{range}</text></g>
            </svg>
          )}
          {width > 0 && <button className="aw-grip" style={{ top: y(can) }} role="slider" aria-label="Team size" aria-valuemin={0} aria-valuemax={most} aria-valuenow={team} title="Drag to try another team size"
            onKeyDown={turn} onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); e.preventDefault() }}
            onPointerMove={(e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) { e.stopPropagation(); resize(people(e)) } }}><span /><span /></button>}
        </div>
        {lanes.map((d) => <Lane key={d.name} d={d} weeks={all.map((p) => p.week)} split={split} at={i} off={!!before} flipped={!!wish && flipped.includes(d.name)} flip={() => setFlipped((f) => (f.includes(d.name) ? f.filter((n) => n !== d.name) : [...f, d.name]))} />)}
      </div>
      {!s.drivers.length && <Ask s={s} />}
    </section>
  )
}

/** Eine Ursache: Schalter links, ihre Wochen rechts auf derselben Zeitachse. */
function Lane({ d, weeks, split, at, off, flipped, flip }: { d: Driver; weeks: string[]; split: number; at: number; off: boolean; flipped: boolean; flip: () => void }) {
  const Icon = ICONS.find(([r]) => r.test(d.name))?.[1] ?? Activity
  const on = d.some ? flipped : !flipped
  const marked = new Set(d.weeks)
  const sure = d.status === 'confirmed' ? `Measured: ${percent(d.effect_pct)}.` : `Probably ${percent(d.effect_pct)}, but only ${Math.round(d.confidence * 100)}% sure, so the forecast counts ${percent(d.counted_pct)}.`
  return (
    <>
      <span className="aw-tipped aw-cause">
        <button role="switch" aria-checked={on} disabled={off} onClick={flip}><i className="aw-switch" /><Icon size={16} /><span>{d.some ? `${d.name.replace(/y? weeks$/, '')} every week` : d.name}</span><b>{percent(d.counted_pct)}</b></button>
        <span className="aw-tip" role="tooltip">{sure} {d.some ? 'Average weather is already in the trend. Switch on to see every coming week with it.' : 'Switch off to see the coming weeks without it.'}</span>
      </span>
      <div className="aw-cause__weeks" data-less={d.counted_pct < 0 || undefined} aria-hidden>
        {weeks.map((w, n) => <i key={w} className={[(d.some ? on && n >= split : marked.has(w)) ? 'mark' : '', n >= split && !on ? 'off' : '', n === at ? 'at' : ''].join(' ')} />)}
      </div>
    </>
  )
}
