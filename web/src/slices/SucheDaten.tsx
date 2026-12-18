import { Check as CheckIcon, ChevronDown, ChevronRight, CircleHelp, Sparkles, X } from 'lucide-react'
import { Fragment, useEffect, useState } from 'react'
import { useItems, type Assessment, type Check } from '../api'
import { Badge, FromAgent, Panel } from '../ui'
import { useLive, type Overview } from './management/data'

type Action = Assessment['next_action']

const actions: Record<Action, [string, string]> = {
  einladen: ['ok', 'Invite'], ansprechen: ['ok', 'Reach out'], behalten: ['ok', 'Keep'], anreichern: ['violet', 'Look further'], pruefen: ['warning', 'Review'], verwerfen: ['serious', 'Drop'],
}
const kinds: Record<string, string> = { candidates: 'Person', competitors: 'Competitor', signals: 'Signal', pools: 'Place' }
const metrics: Record<string, string> = {
  pool_wechselbereit: 'people open to a move', konkurrenz_offene_stellen: 'openings elsewhere', lohn_markt_median: 'market wage in €', machbarkeit: 'is outreach enough',
  offene_stellen: 'open jobs', stellenanzeige: 'job ad', einwohner: 'residents', radwege_ausbau: 'more bike lanes', haushalte_singapore: 'households in Singapore', lieferdienst_nachfrage: 'delivery demand',
  einsatzzahlen_rettung: 'ambulance calls', paketaufkommen: 'parcel volume', pv_foerderung: 'solar subsidy', pv_foerderung_betriebe: 'solar subsidy for firms', pv_foerderung_land: 'solar subsidy of the state', pv_zubau_trend: 'solar growth', studierende: 'students',
  semesterstart: 'new semester', gastro_30km: 'restaurants nearby', live_trend: 'live trend', treffer: 'search hit', pool_treffer: 'pool hit',
}
const poolKinds: Record<string, string> = { uni: 'university', verein: 'club', gruppe: 'group', firma: 'company', jobboerse: 'job board', schule: 'school' }
const flags: Record<string, string> = { group_not_person: 'Group, not a person', ratgeber: 'Article', tot: 'Inactive', kein_kontaktweg: 'No contact', nicht_live: 'Stored copy', duplikat: 'Duplicate', generisch: 'Too general', profil_warnzeichen: 'Warning sign', spam_domain: 'Spam site', veraltet: 'Out of date', no_go: 'No-go' }
const flagName = (f: string) => flags[f] ?? f.replaceAll('_', ' ')
const words = (s: string) => metrics[s] ?? s.replaceAll('_', ' ')
const status: Record<Check['status'], [string, string]> = { erfuellt: ['ok', 'Met'], unbekannt: ['', 'Unknown'], nicht_erfuellt: ['critical', 'Not met'] }
const icons = { erfuellt: CheckIcon, unbekannt: CircleHelp, nicht_erfuellt: X }

type Source = { type: string; start: number; learned: number; found: number; invited: number; hired: number; rejected: number; dropped: number }

const Bar = ({ value }: { value: number }) => (
  <span className="hx-cell-lines"><span>{value}</span><span className="meter"><i style={{ width: `${value}%` }} /></span></span>
)

/** Was der Agent über alles weiß, was reinkommt: Prüfungen, gelernte Quellen und Regeln. Für die Suche-Seite. */
export function SucheDaten() {
  const assessments = useItems('assessments')
  const lessons = useItems('lessons')
  const examples = useLive<Overview>('overview')?.learned.filter((l) => l.example) ?? []
  const candidates = useItems('candidates')
  const competitors = useItems('competitors')
  const signals = useItems('signals')
  const pools = useItems('pools')
  const [filter, setFilter] = useState<Action | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [sources, setSources] = useState<Record<string, Source>>({})
  useEffect(() => {
    fetch('/api/suche/sources').then((r) => (r.ok ? r.json() : {})).then(setSources).catch(() => setSources({}))
  }, [assessments.length, lessons.length, candidates])

  const names = new Map<string, [string, string]>()
  candidates.forEach((c) => names.set(c.id, [`${c.name}, ${c.role}`, `${c.region}, ${c.source}`]))
  competitors.forEach((c) => names.set(c.id, [c.name, `${c.region}, ${c.note}`]))
  pools.forEach((p) => names.set(p.id, [p.name, `${p.place || p.region}, ${poolKinds[p.kind] ?? p.kind}`]))
  signals.forEach((s) => names.set(s.id, [`${s.source === 'Machbarkeit' ? 'Outreach check' : s.source}: ${words(s.metric)}${s.value !== null ? ` ${s.value.toLocaleString('en-GB')}` : ''}`, `${s.region}${s.period ? `, ${s.period}` : ''}`]))
  const order: Action[] = ['einladen', 'ansprechen', 'anreichern', 'pruefen', 'behalten', 'verwerfen']
  const shown = assessments
    .filter((a) => !filter || a.next_action === filter)
    .toSorted((a, b) => order.indexOf(a.next_action) - order.indexOf(b.next_action) || b.fit - a.fit)

  const listed = Object.entries(sources).toSorted((x, y) => y[1].learned - x[1].learned)
  return (
    <div className="hx-stack scores">
      <div className="hx-row wrap">
        <button className="hx-chip" aria-pressed={filter === null} onClick={() => setFilter(null)}>All<span className="hx-count">{assessments.length}</span></button>
        {order.map((key) => (
          <button key={key} className="hx-chip" aria-pressed={filter === key} onClick={() => setFilter(filter === key ? null : key)}>
            {actions[key][1]}<span className="hx-count">{assessments.filter((a) => a.next_action === key).length}</span>
          </button>
        ))}
      </div>
      {shown.length === 0 && <p className="hx-ink-2">Nothing scored yet. Run the search and each find gets a score here.</p>}
      {shown.length > 0 && <div className="hx-panel clip">
        <table className="hx-table">
          <thead><tr><th>Found</th><th>Fit</th><th>Trust</th><th>Warnings</th><th>Next step</th></tr></thead>
          <tbody>
            {shown.map((a) => {
              const [full, fullSub] = names.get(a.target_id) ?? [a.target_id, '']
              const cut = (t: string, n: number) => (t.length > n ? `${t.slice(0, n - 1)}…` : t)
              const [title, sub] = [cut(full, 60), cut(fullSub, 70)]
              return (
                <Fragment key={a.id}>
                  <tr onClick={() => setOpen(open === a.id ? null : a.id)} className="clickable">
                    <td>
                      <span className="hx-row">
                        {open === a.id ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                        <span className="hx-cell-lines"><span className="strong">{title}</span><span className="hx-cell-sub">{kinds[a.target_kind] ?? a.target_kind}, {sub}</span></span>
                      </span>
                    </td>
                    <td>{a.relevant ? <Bar value={a.fit} /> : <Badge tone="serious">Not relevant</Badge>}</td>
                    <td><Bar value={a.trust} /></td>
                    <td><span className="hx-row">{a.red_flags.map((f) => <Badge key={f.flag} tone={f.hard ? 'critical' : 'warning'}>{flagName(f.flag)}</Badge>)}</span></td>
                    <td><Badge tone={actions[a.next_action][0]}>{a.next_action === 'anreichern' && <Sparkles size={14} />}{actions[a.next_action][1]}</Badge></td>
                  </tr>
                  {open === a.id && (
                    <tr>
                      <td colSpan={5}>
                        <div className="hx-stack">
                          {a.reasons.map((r) => <FromAgent key={r}>{r}</FromAgent>)}
                          {a.red_flags.map((f) => <FromAgent key={f.flag}>{flagName(f.flag)}: {f.reason}</FromAgent>)}
                          {a.checklist.length > 0 && (
                            <table className="hx-table">
                              <thead><tr><th>Checklist</th><th>Status</th><th>Evidence</th></tr></thead>
                              <tbody>
                                {a.checklist.map((c) => {
                                  const Icon = icons[c.status]
                                  return (
                                    <tr key={c.item}>
                                      <td><span className="hx-cell-lines"><span>{c.item}</span><span className="hx-cell-sub">{c.must ? 'Must' : 'Nice to have'}</span></span></td>
                                      <td><Badge tone={status[c.status][0]}><Icon size={14} />{status[c.status][1]}</Badge></td>
                                      <td className="hx-ink-2">{c.evidence.startsWith('http') ? <a className="hx-link" href={c.evidence} target="_blank" rel="noopener">{c.evidence}</a> : c.evidence}</td>
                                    </tr>
                                  )
                                })}
                              </tbody>
                            </table>
                          )}
                          {a.enriched && <span className="hx-ink-2">The agent searched once more.</span>}
                        </div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </table>
      </div>}
      <div className="two">
        <Panel title="How much the agent trusts each source">
          {listed.length === 0 && <p className="hx-ink-2">No source has been used yet.</p>}
          {listed.length > 0 && <table className="hx-table">
            <thead><tr><th>Source</th><th className="hx-num">At start</th><th className="hx-num">Now</th><th className="hx-num">Found</th><th className="hx-num">Invited</th><th className="hx-num">Rejected</th></tr></thead>
            <tbody>
              {listed.map(([name, s]) => (
                <tr key={name}>
                  <td><span className="hx-cell-lines"><span className="strong">{name}</span><span className="hx-cell-sub">{s.type}</span></span></td>
                  <td className="hx-num">{Math.round(s.start * 100)}</td>
                  <td className="hx-num">
                    <b>{Math.round(s.learned * 100)}</b>{' '}
                    {s.learned !== s.start && <Badge tone={s.learned > s.start ? 'ok' : 'serious'}>{s.learned > s.start ? '+' : ''}{Math.round((s.learned - s.start) * 100)}</Badge>}
                  </td>
                  <td className="hx-num">{s.found}</td>
                  <td className="hx-num">{s.invited}</td>
                  <td className="hx-num">{s.rejected + s.dropped}</td>
                </tr>
              ))}
            </tbody>
          </table>}
        </Panel>
        <Panel title="What the agent learned" meta={<Badge tone="violet"><Sparkles size={14} />{lessons.length} {lessons.length === 1 ? 'rule' : 'rules'}</Badge>}>
          {lessons.length + examples.length === 0 && <p className="hx-ink-2">Nothing yet. The agent adds a rule when you choose a budget, hire or reject.</p>}
          {lessons.toReversed().map((l) => <FromAgent key={l.id}>{l.rule}</FromAgent>)}
          
          {examples.map((l) => <FromAgent key={l.id}>{l.rule}</FromAgent>)}
        </Panel>
      </div>
    </div>
  )
}
