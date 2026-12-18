import { Calculator, MapPinPlus } from 'lucide-react'
import { date, Person, Tip, weeks, type Situation } from './AuswertungTeile'

function groups(s: Situation) {
  const there = s.available - s.hired
  const trend = Math.max(0, s.by_trend - there)
  const asked = Math.max(0, s.required - Math.max(s.by_trend, there))
  const spare = Math.max(0, s.hired - trend - asked)
  return [
    { key: 'there', count: there + spare, hired: spare },
    { key: 'trend', count: trend, hired: Math.min(s.hired, trend) },
    { key: 'asked', count: asked, hired: Math.min(asked, Math.max(0, s.hired - trend)) },
  ]
}

/** Jede gebrauchte Person ein Platz. In der Vorschau: neue Plätze hervorgehoben, wegfallende durchgestrichen. */
export function Leute({ s, before, how, when, trying }: { s: Situation; before?: Situation; how: () => void; when?: string; trying?: boolean }) {
  const was = before && groups(before)
  const all = groups(s).map((g, i) => ({ ...g, was: was ? was[i].count : g.count }))
  const total = all.reduce((n, g) => n + Math.max(g.count, g.was), 0)
  const label: Record<string, string> = { there: trying ? 'in the team you try out' : 'you already have', trend: s.peak?.people ? 'needed for more orders, all year' : 'needed for more orders', asked: s.new ? 'you asked for' : 'extra, because you asked' }
  const why: Record<string, string> = {
    there: 'People you can plan with at the start.',
    trend: `${s.jobs} ${s.unit} a week ÷ ${s.jobs_per_person} per person = ${s.by_trend} people.${s.peak?.people === 0 ? ' They also handle a rainy or a holiday week.' : ''}`,
    asked: s.new ? `You asked for ${s.wanted} people in ${s.place}.` : `You asked for ${s.wanted} new people. The trend alone explains ${all[1].count}.`,
  }
  return (
    <div className="aw-people" role="group" aria-label="People">
      <div className="aw-answer">
        <p className="aw-big">{before && before.missing !== s.missing && <s>{before.missing}</s>}{s.missing}</p>
        <p><b>{s.missing === 1 ? 'person' : 'people'} missing</b></p>
        <p className="hx-ink-2">{when ?? <>by {before && before.start !== s.start && <s>{date(before.start)}</s>} {date(s.start)}, in {weeks(s.weeks_to_start)}</>}</p>
      </div>
      <div className="aw-crowd" data-size={total <= 30 ? 'l' : total <= 80 ? 'm' : 's'}>
        {all.filter((g) => g.count || g.was).map((g) => (
          <div key={g.key} className={`aw-group ${g.key}`} tabIndex={0}>
            <span className="aw-slots">
              {Array.from({ length: Math.max(g.count, g.was) }, (_, i) => (
                <Person key={i} state={[i < g.hired ? 'hired' : g.key === 'there' ? 'there' : 'open', i >= g.count ? 'gone' : i >= g.was ? 'new' : ''].join(' ')} />
              ))}
            </span>
            <span className="aw-glabel"><b>{g.was !== g.count && <s>{g.was}</s>}{g.count}</b> {label[g.key]}{g.hired > 0 && <span className="aw-hired">{g.hired} hired</span>}</span>
            <span className="aw-tip" role="tooltip">{why[g.key]}</span>
          </div>
        ))}
        {!!s.peak?.people && (
          <div className="aw-group peak" tabIndex={0}>
            <span className="aw-slots">{Array.from({ length: s.peak.people }, (_, i) => <Person key={i} state="peak" />)}</span>
            <span className="aw-glabel"><b>{s.peak.people}</b> only for peak weeks</span>
            <span className="aw-tip" role="tooltip">{`Only for ${s.peak.drivers.join(', ').toLowerCase() || 'the busiest week'}, so not part of the ${s.missing} missing.${s.peak.form ? ` Capacity Planner: ${s.peak.form}.` : ''}`}</span>
          </div>
        )}
        {s.new && <p className="aw-opening"><MapPinPlus size={16} /><span><b>{s.place} is new: no orders to learn from yet.</b> {s.missing ? 'The number comes from your sentence.' : 'Say above how many people you need there.'} {s.like ? `What a person handles and earns is taken from ${s.like}.` : 'Income per job is not known, so lost income is not counted.'}</span></p>}
      </div>
      <Tip k="h" text={`How this is calculated, with the ${s.unit} per week behind it.`}><button className="hx-btn hx-btn--ghost hx-btn--icon" aria-label="How this is calculated" onClick={how}><Calculator size={16} /></button></Tip>
    </div>
  )
}
