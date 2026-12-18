import { ChevronRight, Sparkles } from 'lucide-react'
import { euro, update, type Decision, type Option } from '../api'
import { AgentTag, mine, what, who, type Way } from './EntscheidenMandate'

export const choose = (d: Decision, i: number) => update('decisions', d.id, { chosen: i })

/** Steht im Grund für die anderen Seiten; hier sagt es schon die Kopfzeile. */
const DEMO_NOTE = ' (Invented for the demo.)'

/** Wochen nach dem Start, wie die Prognose sie in den Weg schreibt. 0 heißt pünktlich, undefined heißt unbekannt. */
function late(o: Option) {
  const weeks = o.detail.match(/(\d+) weeks? after the start/)
  return weeks ? Number(weeks[1]) : /on time for the start/i.test(o.detail) ? 0 : undefined
}

const weeks = (n: number) => `${n} ${n === 1 ? 'week' : 'weeks'}`

/** Die eine Frage in der Mitte: je Weg eine Zeile, Preis und Zeit untereinander. Grund und Einzelheiten hinter einem Klick. */
export function Frage({ decision: d, way }: { decision: Decision; way?: Way }) {
  const advice = d.topic && !mine(d) ? d.options[d.recommended] : undefined
  const score = d.kind === 'hire' ? d.reason.match(/^Score (\d+) of 10/)?.[1] : undefined
  const money = d.options.some((o) => o.cost_eur > 0)
  const longest = Math.max(...d.options.map((o) => o.weeks), 0)
  const behind = d.options.find((o) => late(o))
  const start = behind && behind.weeks - late(behind)!
  const why = d.reason.replace(DEMO_NOTE, '')
  return (
    <section className="hx-panel en-ask">
      <p className="en-asks"><AgentTag name={who(d)} />{[what(d), limit(d, way, advice?.cost_eur ?? 0)].filter(Boolean).join(', ')}</p>
      <div className="en-q"><h2>{d.question}</h2>{score && <a className="en-score" href="#gespraech" title="Open the interview behind this score"><b>{score}</b> of 10 in the interview</a>}</div>
      <div className="en-opts" data-time={longest > 0 || undefined} data-money={money || undefined}>
        {d.options.map((o, i) => (
          <button key={i} className="opt" data-key={i + 1} data-pick={o === advice || undefined} onClick={() => choose(d, i)}>
            <span className="opt__name">{o.label}{o === advice && <Sparkles size={16} className="en-pick" aria-label="Suggested by the agent" />}</span>
            {money && <span className="opt__eur">{euro(o.cost_eur)}</span>}
            {longest > 0
              ? <span className="en-time"><Time weeks={o.weeks} start={start} longest={longest} /><span>{o.weeks > 0 && weeks(o.weeks)}</span><Late n={late(o)} /></span>
              : money && o.detail.length < 40 && <span className="en-short">{o.detail}</span>}
          </button>
        ))}
        {d.options.length === 0 && <p className="hx-ink-2">This agent sent no options to choose from.</p>}
      </div>
      {why && (
        <details className="en-why">
          <summary><ChevronRight size={16} />Why, and what each one means</summary>
          <p>{why}</p>
          <dl>{d.options.filter((o) => o.detail).map((o) => <div key={o.label}><dt>{o.label}</dt><dd>{o.detail}</dd></div>)}</dl>
        </details>
      )}
    </section>
  )
}

/** Wie lange es dauert, auf derselben Skala für alle Wege. Was nach dem Starttag liegt, ist gelb. */
const Time = ({ weeks, start, longest }: { weeks: number; start?: number; longest: number }) => (
  <span className="en-bar" aria-hidden="true">
    <i style={{ width: `${(100 * Math.min(weeks, start ?? weeks)) / longest}%` }} />
    {start !== undefined && weeks > start && <i data-late style={{ left: `${(100 * start) / longest}%`, width: `${(100 * (weeks - start)) / longest}%` }} />}
  </span>
)

const Late = ({ n }: { n?: number }) => (n === undefined ? null : <span className="en-late" data-late={n > 0 || undefined}>{n ? `${weeks(n)} late` : 'On time'}</span>)

/** Warum trotz Mandat gefragt wird. */
function limit(d: Decision, way: Way | undefined, eur: number) {
  if (mine(d)) return ''
  return way?.state === 'alone' && way.max_eur !== null && eur > way.max_eur ? `over ${euro(way.max_eur)}, so it asks` : ''
}
