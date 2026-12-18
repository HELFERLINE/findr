import { useEffect, useState } from 'react'
import { Armchair } from 'lucide-react'
import { stream, useItems } from '../../api'
import { useDark, useNarrow } from '../../theme'
import { Parts } from '../../ui'
import { TONE, isManager, type Agent, type State } from '../Buero'
import LiveMap, { PLACES, find } from './LiveMap'
import { useOrdersLayer } from './OrdersLayer'
import { COUNTRIES, STATUS, useWorld } from '../../data/europe'
import '../buero.css'

type Mode = 'working' | 'waiting' | 'idle'
const mode = (a: Agent, now: number): Mode =>
  a.waiting.length ? 'waiting' : a.current || (a.last && now - a.last.at < 30) ? 'working' : 'idle'
const status = (a: Agent, m: Mode) =>
  m === 'waiting' ? `waiting for you: ${a.waiting[0].question}` : m === 'working' ? (a.current?.goal ?? a.last?.text ?? 'working') : 'ready'

/** Office state of every region, refreshed whenever an agent does something. */
function useAllOffices() {
  const [all, setAll] = useState<State[]>([])
  useEffect(() => {
    let stop = false
    const get = (r: string) => fetch(`/api/suche/buero/state?region=${encodeURIComponent(r)}`).then((x) => x.json() as Promise<State>)
    const load = async () => {
      try {
        const first = await get('')
        const rest = await Promise.all(first.regions.filter((r) => r !== first.region).map(get))
        if (!stop) setAll([first, ...rest])
      } catch { /* server not up yet */ }
    }
    load()
    let t: ReturnType<typeof setTimeout> | undefined
    const changed = (e: MessageEvent) => {
      if (['missions', 'activities', 'decisions', 'messages', 'needs', 'ready'].includes(e.data)) { clearTimeout(t); t = setTimeout(load, 300) }
    }
    stream.addEventListener('message', changed)
    const every = setInterval(load, 15000)
    return () => { stop = true; stream.removeEventListener('message', changed); clearInterval(every); clearTimeout(t) }
  }, [])
  return all
}

/** One map pin per regional office. The figures are the working agents; the link opens that office. */
function Pin({ s, mine, style }: { s: State; mine: (id: string) => boolean; style: React.CSSProperties }) {
  const now = s.now
  // Open decisions are global in the office state; on the map each one only counts for the region it is about.
  const agents = s.agents.filter((a) => !isManager(a.key)).map((a) => ({ ...a, waiting: a.waiting.filter((w) => mine(w.id)) }))
  const modes = agents.map((a) => mode(a, now))
  const working = modes.filter((m) => m === 'working').length
  const waiting = agents.reduce((n, a) => n + a.waiting.length, 0)
  return (
    <a className="ofm-pin" style={style} href={`#organization/offices/${encodeURIComponent(s.region)}`} title={`Open the ${s.region} office`}>
      <span className="ofm-pin__head"><Armchair size={14} /><b>{s.region}</b><span>office</span></span>
      <span className="ofm-pin__team">
        {agents.map((a, i) => (
          <i key={a.key} className="ofm-fig" data-tone={TONE[a.key]} data-mode={modes[i]} title={`${a.name}: ${status(a, modes[i])}`}><i /></i>
        ))}
      </span>
      <span className="ofm-pin__meta">
        <Parts of={[`${working} working`, waiting > 0 && <span className="ofm-pin__wait">{waiting} waiting for you</span>]} />
      </span>
    </a>
  )
}

/** Far out the full pin would cover half a country: a dot with the office name and what waits there. */
function Dot({ s, mine, label, style }: { s: State; mine: (id: string) => boolean; label: boolean; style: React.CSSProperties }) {
  const waiting = s.agents.filter((a) => !isManager(a.key)).reduce((n, a) => n + a.waiting.filter((w) => mine(w.id)).length, 0)
  return (
    <a className="ofm-dot" style={style} data-wait={waiting > 0 || undefined} href={`#organization/offices/${encodeURIComponent(s.region)}`}
      title={`${s.region} office${waiting ? `, ${waiting} waiting for you` : ''}. Open it`}>
      <i />{label && <b>{s.region}{waiting > 0 && <span className="hx-count">{waiting}</span>}</b>}
    </a>
  )
}

/** One market of the roll-out (data/europe.ts): a small dot in its status colour, name and progress when there is room. */
function Market({ m, label, style }: { m: (typeof COUNTRIES)[number]['markets'][number]; label: boolean; style: React.CSSProperties }) {
  return (
    <a className="ofm-mkt" style={style} data-tone={STATUS[m.status].tone} href="#organization/expansion"
      title={`${m.city}: ${STATUS[m.status].name}, ${m.progress}%. ${m.hired} hired, ${m.open_roles} open roles`}>
      <i />{label && <b>{m.city} <span>{m.status === 'live' ? STATUS[m.status].name : `${m.progress}%`}</span></b>}
    </a>
  )
}

/** Live map: every regional office sits on the map, and a click opens it under Organization.
 * In the page, wheel zoom needs ctrl/⌘ (or a trackpad pinch) so the page keeps scrolling; +/- and Overview sit on the map.
 * `bleed` is the Map tab: the same map, full size, without the panel around it, and the plain wheel zooms. */
export default function OfficeMap({ height = 'clamp(520px, 72vh, 820px)', bleed = false }: { height?: number | string; bleed?: boolean }) {
  const night = useDark()
  const narrow = useNarrow()
  const offices = useAllOffices()
  const decisions = useItems('decisions')
  const needs = useItems('needs')
  const people = useItems('candidates')
  // Which region a decision is about: its need, its candidate, a region named in the text, else the first office.
  const regionOf = (id: string) => {
    const d = decisions.find((x) => x.id === id)
    if (!d) return ''
    const r = needs.find((n) => n.id === d.need_id)?.region ?? people.find((c) => c.id === d.candidate_id)?.region
    if (r) return r.toLowerCase()
    const text = `${d.question} ${d.reason}`.toLowerCase()
    return (offices.find((o) => text.includes(o.region.toLowerCase())) ?? offices[0])?.region.toLowerCase() ?? ''
  }
  const orders = useOrdersLayer()
  useWorld()
  const located = offices.map((s) => ({ s, ll: PLACES[find(s.region) ?? ''] as [number, number] | undefined }))
  const map = (
    <LiveMap
      height={height}
      big={bleed && !narrow}
      dark={bleed && night}
      roam={bleed}
      scrollZoom="cooperative"
      controls
      start="europe"
      extra={located.flatMap((o) => (o.ll ? [o.ll] : []))}
      onMap={orders.onMap}
      overlay={(at, zoom) => [markets(at, zoom), orders.overlay(at), officePins(at, zoom)]}
    />
  )
  // Markets of the European roll-out under everything else; a city that already has an office shows the office instead.
  function markets(at: (ll: [number, number]) => { left: number; top: number }, zoom: number) {
    const taken = (m: { ll: [number, number] }) => located.some(({ ll }) => ll && Math.abs(ll[0] - m.ll[0]) < 0.1 && Math.abs(ll[1] - m.ll[1]) < 0.1)
    const all = COUNTRIES.filter((c) => c.status !== 'not_planned').flatMap((c) => c.markets).filter((m) => !taken(m))
    const placed: { left: number; top: number }[] = located.flatMap(({ ll }) => (ll ? [at(ll)] : []))
    // Biggest pipelines get their name first; the rest stay dots (with a tooltip) until there is room.
    return all.toSorted((a, b) => b.candidates - a.candidates).map((m) => {
      const pos = at(m.ll)
      const label = zoom >= 2.8 && !placed.some((q) => Math.abs(q.left - pos.left) < 110 && Math.abs(q.top - pos.top) < 20)
      if (label) placed.push(pos)
      return <Market key={m.id} m={m} label={label} style={pos} />
    })
  }
  // The office pins (dots when far out); the orders layer sits under them.
  function officePins(at: (ll: [number, number]) => { left: number; top: number }, zoom: number) {
    const placed: { left: number; top: number }[] = []
    if (zoom < 6.5) {
      // Dots stay on their place; a name that would touch another one is left out (the dot keeps its tooltip).
      return located.map(({ s, ll }) => {
        if (!ll) return null
        const pos = at(ll)
        const label = !placed.some((q) => Math.abs(q.left - pos.left) < 90 && Math.abs(q.top - pos.top) < 20)
        if (label) placed.push(pos)
        return <Dot key={s.region} s={s} label={label} mine={(id) => regionOf(id) === s.region.toLowerCase()} style={pos} />
      })
    }
    return located.map(({ s, ll }) => {
      if (!ll) return null
      const pos = at(ll)
      // Nearby offices move up or down instead of covering each other, and stay inside the map.
      const free = (dy: number) => pos.top + dy > 80 && !placed.some((q) => Math.abs(q.left - pos.left) < 190 && Math.abs(q.top - (pos.top + dy)) < 76)
      const dy = [0, -80, 80, -160, 160, 240].find(free) ?? 0
      placed.push({ left: pos.left, top: pos.top + dy })
      return (
        <Pin key={s.region} s={s} mine={(id) => regionOf(id) === s.region.toLowerCase()} style={{ ...pos, marginTop: dy }} />
      )
    })
  }
  if (bleed) return <div className="ofm ofm--bleed">{map}</div>
  return (
    <div className="ofm">
      <section className="hx-panel ofm-map">
        <header className="hx-panel__header">
          <h2 className="hx-panel__title">Where the agents are working</h2>
          <span className="hx-spacer" />
          <span className="hx-ink-2"><Parts of={["Offices and markets worldwide", "Click an office to open it", "ctrl/⌘ + scroll to zoom"]} /></span>
        </header>
        {map}
      </section>
    </div>
  )
}
