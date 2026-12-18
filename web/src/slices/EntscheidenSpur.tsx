import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, Lightbulb, Search, Sparkles, TrendingUp, Users, X } from 'lucide-react'
import { euro, stream, type Decision } from '../api'
import './entscheidenSpur.css'

type Step = { id: string; lane: 'plan' | 'search' | 'people' | 'learned' | 'agent'; big: string; title: string; detail: string; href: string; at: number | null; col: number; link: string | null; decision_id?: string }
type Trail = { decision: Decision; outcome: { strong: string; rest: string } | null; asked_at: number; chosen_at: number | null; recorded: boolean; spent_eur: number; before: Step[]; after: Step[] }

const ICONS = { plan: TrendingUp, search: Search, people: Users, learned: Lightbulb, agent: Sparkles }
const PAGES: Record<string, string> = { auswertung: 'Forecast', suche: 'Taking action', gespraech: 'Interviews', data: 'Data', organization: 'Decisions' }

/** So viele Spalten passen neben die Entscheidung; was noch weiter weg ist, steht in der Spur der nächsten Entscheidung. */
const FAR = 4

function useTrail(id: string) {
  const [trail, setTrail] = useState<Trail | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let stale = false, timer = 0
    const load = () => fetch(`/api/spur/${id}`).then(async (r) => {
      if (!r.ok) throw new Error(`${r.status}`)
      const now = await r.json()
      if (!stale) { setTrail(now); setError('') }
    }).catch((e) => stale || setError(String(e.message)))
    const soon = () => { clearTimeout(timer); timer = window.setTimeout(load, 600) }
    load()
    stream.addEventListener('changes', soon)
    return () => { stale = true; clearTimeout(timer); stream.removeEventListener('changes', soon) }
  }, [id])
  return { trail, error }
}

const clock = (at: number) => new Date(at * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

/** Links, was vorher war, in der Mitte die Entscheidung, rechts, was daraus wurde. */
export function Spur({ id, close }: { id: string; close: () => void }) {
  const [path, setPath] = useState([id])
  const { trail, error } = useTrail(path.at(-1)!)
  if (!trail) return <section className="sp sp--wait">{error ? `Could not load this: ${error}` : <span className="hx-spinner" />}</section>

  const { decision: d } = trail
  const before = trail.before.filter((s) => s.col <= FAR), after = trail.after.filter((s) => s.col <= FAR)
  const columns = (side: Step[]) => Array.from({ length: Math.max(0, ...side.map((s) => s.col)) }, (_, i) => side.filter((s) => s.col === i + 1))
  const option = d.options[d.chosen ?? -1]
  const go = (to: string) => setPath([...path, to])
  return (
    <section className="sp" onKeyDown={(e) => e.key === 'Escape' && close()}>
      <button className="hx-btn hx-btn--sm hx-btn--ghost hx-btn--icon sp-close" data-key="esc" onClick={close} title="Close (Esc)" aria-label="Close"><X size={16} /></button>
      {path.length > 1 && <button className="hx-btn hx-btn--sm hx-btn--ghost sp-back" onClick={() => setPath(path.slice(0, -1))} title="Back to the decision you came from"><ArrowLeft size={15} />Back</button>}
      <Lines key={d.id} steps={[...before.map((s) => ({ from: s.id, to: s.link ?? 'decision' })), ...after.map((s) => ({ from: s.link ?? 'decision', to: s.id }))]}>
        <div className="sp-flow">
          {columns(before).reverse().map((col, i) => <Column key={`b${i}`} of={col} go={go} />)}
          <div className="sp-col"><div className="sp-me" data-step="decision" title={`${d.reason}\n${clock(trail.chosen_at ?? trail.asked_at)}`}>
            <span>{d.question}</span>
            <b>{option ? [option.label, option.cost_eur > 0 && euro(option.cost_eur)].filter(Boolean).join(', ') : 'No answer yet'}</b>
          </div></div>
          {columns(after).map((col, i) => <Column key={`a${i}`} of={col} go={go} />)}
          {after.length === 0 && <p className="sp-none">Nothing came of it yet</p>}
        </div>
      </Lines>
      {!trail.recorded && <p className="sp-note">Decided before Findr kept track of what came of it, so some steps are missing.</p>}
    </section>
  )
}

const Column = ({ of, go }: { of: Step[]; go: (id: string) => void }) => <div className="sp-col">{of.map((s) => <Card key={s.id} step={s} go={go} />)}</div>

function Card({ step: s, go }: { step: Step; go: (id: string) => void }) {
  const Icon = ICONS[s.lane]
  const inside = <><Icon size={16} /><span>{s.big && <b>{s.big}</b>}<span>{s.title}</span></span></>
  const tip = [s.detail, s.at && clock(s.at), s.decision_id ? 'Click to see what came of this one' : `Click to open ${PAGES[s.href.slice(1).split('/')[0]] ?? 'the page'}`].filter(Boolean).join('\n')
  const common = { className: 'sp-step', 'data-step': s.id, 'data-lane': s.lane, title: tip }
  return s.decision_id ? <button {...common} onClick={() => go(s.decision_id!)}>{inside}</button> : <a {...common} href={s.href}>{inside}</a>
}

/** Eine Linie je gespeichertem Auslöser, hinter den Karten. */
function Lines({ steps, children }: { steps: { from: string; to: string }[]; children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null)
  const [paths, setPaths] = useState<string[]>([])
  const wanted = JSON.stringify(steps)
  const draw = useCallback(() => {
    const el = box.current!
    const zero = el.getBoundingClientRect()
    const find = (id: string) => el.querySelector(`[data-step="${CSS.escape(id)}"]`)?.getBoundingClientRect()
    setPaths((JSON.parse(wanted) as typeof steps).flatMap(({ from, to }) => {
      const a = find(from), b = find(to)
      if (!a || !b) return []
      const mid = (r: DOMRect) => r.top + r.height / 2 - zero.top
      const x1 = a.right - zero.left, x2 = b.left - zero.left
      const y1 = mid(a), y2 = mid(b)
      const bend = (x2 - x1) / 2
      return [`M${x1} ${y1}C${x1 + bend} ${y1} ${x2 - bend} ${y2} ${x2} ${y2}`]
    }))
  }, [wanted])
  useLayoutEffect(() => {
    draw()
    const seen = new ResizeObserver(draw)
    seen.observe(box.current!)
    return () => seen.disconnect()
  }, [draw])
  return <div className="sp-lines" ref={box}><svg aria-hidden="true">{paths.map((p) => <path key={p} d={p} />)}</svg>{children}</div>
}
