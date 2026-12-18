import { ChartSpline, MessageCircle, Search, Video, type LucideIcon } from 'lucide-react'
import { useItems, type Candidate } from '../../api'
import { Panel } from '../../ui'
import ChiefHealth from './ChiefHealth'
import Figures, { splitRegions } from './Figures'
import { Duels } from './Lab'
import { AGENTS } from './LiveMap'
import OfficeMap from './OfficeMap'
import { clock, eur, pct, useHealth, type HealthItem, type Overview as Data } from './data'
import { entries, lessons } from './feed'
import '../cast.css'
import './overview.css'
import ApplyQR from '../apply/ApplyQR'

const STAGES: Record<Candidate['stage'], string> = { found: 'Found', invited: 'Invited', interviewed: 'Interviewed', hired: 'Hired', rejected: 'Rejected' }
const ICON: Record<string, LucideIcon> = { suche: Search, gespraech: Video, auswertung: ChartSpline, management: MessageCircle }

function due(x: HealthItem) {
  if (x.slack_days === null) return null
  const [tone, text] = x.slack_days < 0 ? ['critical', `${-x.slack_days} ${x.slack_days === -1 ? 'day' : 'days'} late`]
    : [x.urgent ? 'warning' : '', x.slack_days === 0 ? 'today' : x.slack_days === 1 ? 'tomorrow' : `in ${x.slack_days} days`]
  return <span className="ov-due" data-tone={tone}>{text}</span>
}

/** What waits for the manager, each line opens its question. */
function Waiting() {
  const items = useHealth()?.items
  if (!items) return null
  const price = (x: HealthItem) => x.options[x.recommended]?.cost_eur ?? 0
  return (
    <Panel title="Decisions" meta={items.length > 5 && <a href="#organization/decisions">All {items.length}</a>}>
      {items.length === 0 && <p className="hx-ink-2">No open questions.</p>}
      <ul className="ov-ask">
        {items.slice(0, 5).map((x) => (
          <li key={x.id}>
            <a data-row href={`#organization/decisions${x.type === 'decision' ? `/${x.id}` : ''}`} title={x.reason}>
              <b>{x.question}</b>
              <span className="hx-num">{price(x) > 0 && eur(price(x))}</span>
              {due(x) ?? <span />}
            </a>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

/** Every place with a plan; the figures above are the sums of these rows. */
function Regions({ o }: { o: Data }) {
  const { planned, idleText } = splitRegions(o)
  return (
    <div className="hx-panel clip ov-regions">
      <table className="hx-table">
        <thead><tr><th>Region</th><th>Missing</th><th>Candidates</th><th>Hiring progress</th><th className="hx-num">Approved</th></tr></thead>
        <tbody>
          {planned.map((r) => (
            <tr key={r.region}>
              <td><span className="hx-cell-lines"><span className="strong">{r.region}</span><span className="hx-cell-sub">{[r.country, ...r.roles].join(', ')}</span></span></td>
              <td>{r.missing} of {r.required}</td>
              <td>{r.candidates}</td>
              <td><span className="mg-progress"><span className="meter"><i style={{ width: pct(r.progress) }} /></span>{pct(r.progress)}</span></td>
              <td className="hx-num">{eur(r.approved_eur)}</td>
            </tr>
          ))}
        </tbody>
        {idleText && <tfoot><tr><td colSpan={5} className="hx-ink-2">{idleText}</td></tr></tfoot>}
      </table>
    </div>
  )
}

/** Who, what, cost and time in columns; agent and time show only where they change. Hover a line for the agent's own words. */
function Feed({ learned }: { learned: string[] }) {
  const known = new Set(learned.map((r) => `Learned: ${r}`))
  const list = entries(useItems('activities').filter((a) => !known.has(a.text))).slice(0, 40)
  return (
    <section className="hx-panel ov-feed">
      <header className="hx-panel__header"><h2 className="hx-panel__title">Recent agent activity</h2></header>
      <div className="ov-feed__room">
        <ul className="ov-feed__list" tabIndex={0} aria-label="Recent agent activity">
          {list.map((e, i) => {
            const Icon = ICON[e.agent] ?? MessageCircle
            const name = AGENTS[e.agent]?.name ?? e.agent
            return (
              <li key={e.id} title={e.full.join('\n')}>
                <span className="ov-who" data-tone={AGENTS[e.agent]?.tone} title={name}><Icon size={16} />{list[i - 1]?.agent !== e.agent && name}</span>
                <span className="ov-line">{e.before}{e.strong && <b>{e.strong}</b>}{e.after}</span>
                <span className="hx-num">{e.cost > 0 && eur(e.cost)}</span>
                <time>{(i === 0 || clock(list[i - 1].at) !== clock(e.at)) && clock(e.at)}</time>
              </li>
            )
          })}
        </ul>
      </div>
    </section>
  )
}

/** One line per lesson: what happened, what the agents took from it, what they do differently now. */
function Learned({ o }: { o: Data }) {
  const list = lessons(o.learned)
  return (
    <section className="hx-panel clip">
      <table className="hx-table ov-learned">
        <thead><tr><th>What happened</th><th>What the agents learned</th><th>What changed</th></tr></thead>
        <tbody>
          {list.map((l) => (
            <tr key={l.id} title={l.full}>
              <td>{l.place && <b>{l.place}</b>}{l.happened}</td>
              <td className="ov-learned__rule">{l.line[0]}{l.line[1] && <b>{l.line[1]}</b>}{l.line[2]}</td>
              <td>{l.change}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

export default function Overview({ o }: { o: Data | null }) {
  const people = useItems('candidates')
  return (
    <div className="ov cast">
      <div className="mg-top"><ChiefHealth />{o && <Figures o={o} />}</div>
      <div className="stages">
        {Object.entries(STAGES).map(([key, name]) => <span key={key}>{name}<span className="hx-count">{people.filter((p) => p.stage === key).length}</span></span>)}
      </div>
      <OfficeMap />
      {o && <Regions o={o} />}
      <div className="ov-now">
        <div className="ov-now__left"><Waiting /><Panel title="Test as applicant"><ApplyQR size={180} /></Panel></div>
        <Feed learned={o?.learned.map((l) => l.rule) ?? []} />
      </div>
      {o && (
        <div className="ov-more">
          {o.experiments.length > 0 && <Panel title="Outreach lab" meta={<span className="hx-ink-2">Two messages go out, the one more people answer stays</span>}><Duels tests={o.experiments} /></Panel>}
          {o.learned.length > 0 && <Learned o={o} />}
          {o.directives.length > 0 && (
            <Panel title="Active directives">
              <ul className="ov-rules">{o.directives.map((d) => <li key={d.id}><span>{d.text}{d.region && <small>{d.region}</small>}</span></li>)}</ul>
            </Panel>
          )}
        </div>
      )}
    </div>
  )
}
