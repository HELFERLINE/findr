import { useEffect, useState } from 'react'
import { CalendarPlus } from 'lucide-react'
import { add, day, useItems } from '../../api'
import { ActionError, useAction } from '../useAction'
import PlanPreview from './PlanPreview'
import './future.css'

type Coming = { id: string; kind: 'plan' | 'market' | 'event' | 'exams'; title: string; place: string; start: string; end: string; note: string; people: number | null; example: boolean }

const MONTHS = 12
const short = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

/** Was kommt, auf einer Achse mit zwölf Monaten: eigene Pläne und markierte Beispiele, darunter ein neuer Plan. */
export default function Future() {
  const plans = useItems('plans')
  const needs = useItems('needs')
  const [coming, setComing] = useState<Coming[]>([])
  useEffect(() => {
    let stale = false
    fetch('/api/entscheiden/kommendes').then((r) => r.json()).then((x) => stale || setComing(x))
    return () => { stale = true }
  }, [plans, needs])

  const now = new Date()
  const first = new Date(now.getFullYear(), now.getMonth(), 1)
  const months = Array.from({ length: MONTHS + 1 }, (_, i) => new Date(now.getFullYear(), now.getMonth() + i, 1))
  const end = new Date(now.getFullYear(), now.getMonth() + MONTHS + 1, 1)
  const at = (d: Date) => Math.max(0, Math.min(100, (100 * (d.getTime() - first.getTime())) / (end.getTime() - first.getTime())))
  const most = Math.max(1, ...coming.map((c) => c.people ?? 0))
  return (
    <div className="hx-stack">
      <section className="hx-panel fu">
        <div className="fu-row fu-head">
          <h2>What is coming</h2>
          <div className="fu-track">{months.map((m) => <span key={+m} style={{ left: `${at(m)}%` }}>{m.toLocaleDateString('en-GB', { month: 'short' })}{(m.getMonth() === 0) && <small>{m.getFullYear()}</small>}</span>)}</div>
          <span className="fu-end">People to find</span>
        </div>
        {coming.map((c) => {
          const from = at(new Date(c.start)), to = c.end && c.end !== c.start ? at(new Date(c.end)) : from
          return (
            <div className="fu-row" key={c.id} data-example={c.example || undefined} title={[c.title, c.end ? `${day(c.start)} to ${day(c.end)}` : day(c.start), c.note].filter(Boolean).join(', ')}>
              <span className="fu-name"><b>{c.title}</b>{c.place && !c.title.includes(c.place) && <small>{c.place}</small>}</span>
              <div className="fu-track">
                {months.map((m) => <i key={+m} style={{ left: `${at(m)}%` }} />)}
                <u style={{ left: `${at(now)}%` }} />
                <span className="fu-mark" data-kind={c.kind} style={{ left: `${from}%`, width: `${to - from}%` }} />
                <span className="fu-date" data-flip={from > 80 || undefined} style={from > 80 ? { right: `${100 - from}%` } : { left: `${to}%` }}>{short(c.start)}</span>
              </div>
              <span className="fu-end">{c.people !== null ? <><span className="fu-bar" style={{ width: `${(60 * c.people) / most}%` }} /><b>{c.people}</b></> : c.note}</span>
            </div>
          )
        })}
      </section>
      <AddPlan />
    </div>
  )
}

function AddPlan() {
  const [text, setText] = useState('')
  const [region, setRegion] = useState('')
  const [start, setStart] = useState('')
  const act = useAction()
  return (
    <section className="hx-panel fu-add">
      <h2>Add a plan</h2>
      <form onSubmit={(e) => { e.preventDefault(); act.run('plan', () => add('plans', { text, region, start }).then(() => { setText(''); setRegion(''); setStart('') })) }}>
        <label className="hx-field"><span className="hx-label">What happens</span><input data-key="e" className="hx-input" required value={text} onChange={(e) => setText(e.target.value)} placeholder="We open in Linz, 10 riders from March" /></label>
        <label className="hx-field"><span className="hx-label">Place</span><input className="hx-input" value={region} onChange={(e) => setRegion(e.target.value)} placeholder="Linz" /></label>
        <label className="hx-field"><span className="hx-label">From</span><input className="hx-input" type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <button className="hx-btn hx-btn--primary" disabled={act.busy === 'plan'} title="The forecast works out how many people are missing and asks you for a budget">{act.busy === 'plan' ? <span className="hx-spinner" /> : <CalendarPlus size={16} />}Add plan</button>
      </form>
      <ActionError error={act.error} />
      <PlanPreview text={text} />
    </section>
  )
}
