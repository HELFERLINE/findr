import { PlatformName } from '../platforms/Platform'
import type { ReactNode } from 'react'
import { euro } from '../api'
import { channelName, date, Person, weeks, type Channel, type Situation, type Way } from './AuswertungTeile'

export type Row = { key: string; way: Way; was?: Way; name: ReactNode; action?: ReactNode; picked?: boolean }

const late = (w: Way) => (w.late ? `${weeks(w.late)} late` : 'On time')
const told = (w: Way) => `${w.arrivals.length === 1 ? 'Found' : `All ${w.arrivals.length} found`} in ${weeks(w.weeks)}, ${w.late ? `${weeks(w.late)} after the work starts` : 'before the work starts'}`

/** Wege untereinander auf einer Zeitachse: je Kanal eine Zeile, jede Person in der Woche, in der sie gefunden ist, daneben das Geld. */
export function Wege({ rows, s, before, channels }: { rows: Row[]; s: Situation; before?: Situation; channels: Channel[] }) {
  const ways = rows.flatMap((r) => [r.way, ...(r.was ? [r.was] : [])])
  const span = Math.max(...ways.map((w) => w.weeks), s.weeks_to_start, before?.weeks_to_start ?? 0) + 1
  const most = Math.max(...ways.map((w) => w.cost_eur + w.lost_eur))
  const at = (week: number) => `${(100 * week) / span}%`
  const moved = before && before.weeks_to_start !== s.weeks_to_start
  const people = Math.max(...ways.map((w) => w.arrivals.length))
  const step = Math.ceil(span / 5)
  return (
    <div className="aw-ways" data-size={people <= 12 ? 'l' : people <= 30 ? 'm' : 's'}>
      <div className="aw-row aw-row--head"><span /><span className="aw-axis"><b style={{ left: at(s.weeks_to_start) }}>Work starts {date(s.start)}</b></span></div>
      {rows.map(({ key, way: w, was, name, action, picked }) => {
        const lanes = channels.filter((c) => w.arrivals.some((a) => a.key === c.key))
        const total = w.cost_eur + w.lost_eur
        return (
          <div key={key} className={`aw-row ${picked ? 'picked' : ''}`}>
            <div className="aw-name">{name}
              <span className="aw-result" data-late={w.late > 0 || undefined} title={told(w)}>{was && late(was) !== late(w) && <s>{late(was)}</s>}{late(w)}{w.late > 0 && <em className="hx-badge" data-tone="warning">Late</em>}</span>
            </div>
            <div className="aw-time" role="img" aria-label={`${w.hires.map((h) => `${h.count} via ${h.channel}`).join(', ')}. ${told(w)}`} title={told(w)}>
              <i className="aw-after" style={{ left: at(s.weeks_to_start) }} />
              {moved && <i className="aw-start was" style={{ left: at(before.weeks_to_start) }} />}
              <i className="aw-start" style={{ left: at(s.weeks_to_start) }} />
              {lanes.map((c) => <Lane key={c.key} name={channelName(c)} found={w.arrivals.filter((a) => a.key === c.key).map((a) => a.week)} span={span} start={s.weeks_to_start} />)}
            </div>
            <div className="aw-money">
              <b>{was && was.cost_eur + was.lost_eur !== total && <s>{euro(was.cost_eur + was.lost_eur)}</s>}{euro(total)}</b> <small>in total</small>
              <Bar way={w} most={most} />
              <span><i className="cost" />{euro(w.cost_eur)} hiring</span>
              {w.lost_eur > 0 && <span title="Income lost because people start after the work does"><i className="lost" />{euro(w.lost_eur)} lost income</span>}
            </div>
            <div className="aw-do">{action}</div>
          </div>
        )
      })}
      <div className="aw-row aw-row--foot"><span /><span className="aw-axis">{Array.from({ length: Math.floor((span - .5) / step) + 1 }, (_, i) => <span key={i} style={{ left: at(i * step) }}>{i ? weeks(i * step) : 'Today'}</span>)}</span></div>
    </div>
  )
}

/** Ein Kanal: sein Name, dann seine Leute in ihren Wochen. */
const Lane = ({ name, found, span, start }: { name: string; found: number[]; span: number; start: number }) => (
  <div className="aw-lane">
    <span className="aw-via"><PlatformName>{name}</PlatformName></span>
    <div className="aw-weeks" style={{ gridTemplateColumns: `repeat(${span}, minmax(0, 1fr))` }}>
      {Array.from({ length: span }, (_, i) => <span key={i}>{found.filter((week) => week === i + 1).map((_, j) => <Person key={j} state={i + 1 > start ? '' : 'ontime'} />)}</span>)}
    </div>
  </div>
)

const Bar = ({ way: w, most }: { way: Way; most: number }) => (
  <span className="aw-bar"><i className="cost" style={{ width: `${most ? (100 * w.cost_eur) / most : 0}%` }} />{w.lost_eur > 0 && <i className="lost" title="Lost income" />}</span>
)

/** Warum dieser Weg: die Summe aus Suche und Entgang je Termin, die kleinste gewinnt. */
export function Summen({ s }: { s: Situation }) {
  const most = Math.max(...s.ways.map((w) => w.cost_eur + w.lost_eur))
  const least = Math.min(...s.ways.map((w) => w.cost_eur + w.lost_eur))
  return (
    <div className="aw-sums">
      <div className="aw-legend"><span>Everyone found in</span><span><i className="cost" />Hiring</span><span><i className="lost" />Lost by starting late</span></div>
      {s.ways.map((w) => {
        const total = w.cost_eur + w.lost_eur
        return <div key={w.weeks} className={total === least ? 'best' : ''}><span>{weeks(w.weeks)}</span><Bar way={w} most={most} /><b>{euro(total)}</b> <small>in total</small></div>
      })}
    </div>
  )
}
