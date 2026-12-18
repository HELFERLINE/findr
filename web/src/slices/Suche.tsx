import { PlatformName } from '../platforms/Platform'
import { Fragment, useEffect, useState } from 'react'
import { Check, Send, Sparkles, Users } from 'lucide-react'
import { euro, initials, update, useItems, type Candidate, type TalentPool } from '../api'
import { Badge, FromAgent, Page, Panel, Parts } from '../ui'
import { SucheDaten } from './SucheDaten'
import { ActionError, postJson, useAction } from './useAction'
import { SucheSatz } from './SucheKaltstart'
import { SucheKanaele } from './SucheKanaele'
import { SucheAgenten } from './SucheAgenten'
import ApplyQR from './apply/ApplyQR'

export const stages: Record<Candidate['stage'], [string, string]> = {
  found: ['violet', 'Found'], invited: ['info', 'Invited'], interviewed: ['teal', 'Interviewed'], hired: ['ok', 'Hired'], rejected: ['', 'Rejected'],
}

const poolKinds: Record<TalentPool['kind'], string> = {
  uni: 'University', verein: 'Club', gruppe: 'Group', firma: 'Company', jobboerse: 'Job board', schule: 'School', community: 'Community', other: 'Other',
}
const poolStatus: Record<TalentPool['status'], [string, string]> = { found: ['violet', 'Found'], contacted: ['info', 'Contacted'], active: ['ok', 'Active'], cold: ['', 'Cold'] }
const time = (at: number) => new Date(at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

type Autopilot = {
  region: string; on: boolean; busy: boolean; next_in: number | null; rounds_last_hour: number; max_per_hour: number
  last: { action: string; label: string; why: string; at: number } | null
}

const post = (path: string, body: unknown) => postJson(`/api/suche/${path}`, body)

export default function Suche() {
  const allPeople = useItems('candidates')
  const allPools = useItems('pools')
  const competitors = useItems('competitors')
  const needs = useItems('needs')
  const activities = useItems('activities').filter((a) => a.agent === 'suche')
  const [needId, setNeedId] = useState('')
  const [running, setRunning] = useState<string[]>([])
  const [open, setOpen] = useState<string | null>(null)
  const budgets = useItems('budgets')
  const latest = useItems('kaltstarts').at(-1)
  const need = needs.find((n) => n.id === needId) ?? needs.find((n) => n.id === latest?.need_id) ?? needs.find((n) => n.required > n.available) ?? needs[0]

  const [pilots, setPilots] = useState<Autopilot[]>([])
  const [tick, setTick] = useState(0)
  const loadPilots = () => fetch('/api/suche/autopilot').then((r) => r.json()).then((p) => { setPilots(p); setTick(0) }).catch(() => {})
  useEffect(() => {
    loadPilots()
    const t = setInterval(() => setTick((n) => (n + 1) % 5 === 0 ? (loadPilots(), n + 1) : n + 1), 1000)
    return () => clearInterval(t)
  }, [activities.length])
  useEffect(() => {
    fetch('/api/suche/status').then((r) => r.json()).then((s) => setRunning(s.running ?? [])).catch(() => {})
  }, [activities.length])

  const people = allPeople.filter((p) => !need || p.need_id === need.id)
  const pools = allPools.filter((p) => !need || p.need_id === need.id).toReversed()
  const reach = pools.reduce((sum, p) => sum + p.reach_estimate, 0)
  const busy = need ? running.includes(need.id) : false
  const spent = activities.reduce((sum, a) => sum + a.cost_eur, 0)
  const budget = need && budgets.findLast((b) => b.region === need.region)
  const pilot = need && pilots.find((p) => p.region === need.region)
  const action = useAction()
  const toggle = (on: boolean) => need && action.run('autopilot', () => post('autopilot', { region: need.region, on }).then(loadPilots))
  const left = pilot?.next_in == null ? null : Math.max(0, pilot.next_in - tick)
  const start = () => need && action.run('run', () => post('run', { need_id: need.id }).then(() => setRunning((r) => [...r, need.id])))

  const log = (
    <>
      <p><b>{euro(spent)}</b> <span className="hx-ink-2">spent by the search so far</span></p>
      {budget && (
        <div>
          <div className="hx-row"><span>{new Date(`${budget.month}-01`).toLocaleDateString('en-GB', { month: 'long' })} budget, {budget.region}</span><span className="hx-spacer" /><b>{euro(budget.spent_eur)} of {euro(budget.monthly_eur)}</b></div>
          <div className="meter"><i style={{ width: `${budget.monthly_eur ? Math.min(100, (100 * budget.spent_eur) / budget.monthly_eur) : 0}%` }} /></div>
        </div>
      )}
      <ul className="log">
        {activities.toReversed().slice(0, 15).map((a) => (
          <li key={a.id}><span>{a.text}</span><span className="hx-num">{a.cost_eur > 0 && euro(a.cost_eur)}</span><time>{time(a.at)}</time></li>
        ))}
      </ul>
    </>
  )

  return (
    <Page
      title="Taking action"
      meta={<span className="hx-ink-2"><Parts of={[pools.length > 0 && `${pools.length} places`, people.length > 0 && `${people.length} ${people.length === 1 ? 'person' : 'people'} found`]} /></span>}
      actions={
        <span className="hx-row">
          {needs.length > 1 && (
            <select className="hx-select" aria-label="Need" value={need?.id ?? ''} onChange={(e) => setNeedId(e.target.value)}>
              {needs.map((n) => <option key={n.id} value={n.id}>{n.role} in {n.region}</option>)}
            </select>
          )}
        </span>
      }
    >
      <ActionError error={action.error} />
      <SucheSatz need={need} />
      <SucheAgenten region={need?.region ?? ''} role={need?.role ?? ''} need={need} search={{ busy: busy || action.busy === 'run', start }} log={log} />
      <div className="two">
        <div className="hx-stack">
          {need && <Panel title="Test as applicant"><ApplyQR needId={need.id} /></Panel>}
          <Panel title={<span className="hx-row"><Users size={16} />Places to find people</span>} meta={reach > 0 && <span className="hx-ink-2">about {reach.toLocaleString('en-GB')} people there</span>}>
            {pools.length === 0 && <p className="hx-ink-2">None yet. The search looks for universities, clubs, groups and job boards.</p>}
            {pools.length > 0 && (
              <table className="hx-table">
                <thead><tr><th>Place</th><th className="hx-num">People</th><th>How to reach</th><th>Status</th></tr></thead>
                <tbody>
                  {pools.map((p) => (
                    <Fragment key={p.id}>
                      <tr>
                        <td style={{ width: '45%', maxWidth: 0 }}>
                          <span className="hx-cell-lines">
                            <a className="hx-link strong" href={p.url} target="_blank" rel="noopener">{p.name}</a>
                            <span className="hx-cell-sub">{poolKinds[p.kind]}, {p.place || p.region}</span>
                            <span className="hx-cell-sub ai"><Sparkles size={14} /><span>{p.why}</span></span>
                          </span>
                        </td>
                        <td className="hx-num">~{p.reach_estimate.toLocaleString('en-GB')}</td>
                        <td style={{ maxWidth: 0, width: '35%' }}>
                          <span className="hx-cell-lines">
                            <span title={p.how_to_reach}>{p.how_to_reach}</span>
                            {p.message && (
                              <button className="hx-btn hx-btn--ghost hx-btn--sm self-start" onClick={() => setOpen(open === p.id ? null : p.id)}>
                                {open === p.id ? 'Hide message' : p.test_id ? 'Show message (A/B test)' : 'Show message'}
                              </button>
                            )}
                          </span>
                        </td>
                        <td>
                          <span className="hx-cell-lines">
                            <Badge tone={poolStatus[p.status][0]}>{p.status === 'found' && p.draft_ready ? 'Draft ready' : poolStatus[p.status][1]}</Badge>
                            {p.status === 'found' && (
                              <button className="hx-btn hx-btn--sm" disabled={action.busy === p.id} onClick={() => action.run(p.id, () => update('pools', p.id, { status: 'contacted' }))}>{action.busy === p.id ? <span className="hx-spinner" /> : <Check size={15} />}Mark as contacted</button>
                            )}
                          </span>
                        </td>
                      </tr>
                      {open === p.id && <tr><td colSpan={4} className="ws-normal"><FromAgent>{p.message}</FromAgent><p className="hx-ink-2">Draft. Nothing is sent automatically.</p></td></tr>}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
          <div className="hx-panel clip">
            <table className="hx-table big">
              <thead><tr><th>People found, and why</th><th>Source</th><th>Stage</th></tr></thead>
              <tbody>
                {people.toReversed().map((p) => (
                  <Fragment key={p.id}>
                  <tr>
                    <td style={{ width: '100%', maxWidth: 0 }}>
                      <span className="hx-row">
                        <span className="hx-avatar">{initials(p.name)}</span>
                        <span className="hx-cell-lines">
                          <span className="strong">{p.name}</span>
                          <span className="hx-cell-sub">{p.role}, {p.region}</span>
                          <span className="hx-cell-sub ai"><Sparkles size={14} /><span>{p.why}</span></span>
                          {p.message && (
                            <button className="hx-btn hx-btn--ghost hx-btn--sm self-start" onClick={() => setOpen(open === p.id ? null : p.id)}>
                              {open === p.id ? 'Hide message' : 'Show message'}
                            </button>
                          )}
                        </span>
                      </span>
                    </td>
                    <td className="ws-nowrap"><a className="hx-link" href={p.source_url} target="_blank" rel="noopener"><PlatformName>{p.source}</PlatformName></a></td>
                    <td>
                      <span className="hx-cell-lines">
                        {['invited', 'interviewed', 'hired'].includes(p.stage)
                          ? <a className="hx-link" href="#gespraech" title="See the interview"><Badge tone={stages[p.stage][0]}>{stages[p.stage][1]}</Badge></a>
                          : <Badge tone={stages[p.stage][0]}>{stages[p.stage][1]}</Badge>}
                        {p.stage === 'found' && (
                          <button className="hx-btn hx-btn--sm" disabled={action.busy === p.id} onClick={() => action.run(p.id, () => update('candidates', p.id, { stage: 'invited' }))}>{action.busy === p.id ? <span className="hx-spinner" /> : <Send size={15} />}Invite to interview</button>
                        )}
                      </span>
                    </td>
                  </tr>
                  {open === p.id && <tr><td colSpan={3} className="ws-normal"><FromAgent>{p.message}</FromAgent></td></tr>}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
          <Panel title="Competitors in the area" meta={<span className="hx-count">{competitors.length}</span>}>
            {competitors.length === 0 && <p className="hx-ink-2">None found yet.</p>}
            {competitors.map((c) => (
              <div key={c.id} className="hx-cell-lines">
                <span><a className="hx-link" href={c.source_url} target="_blank" rel="noopener">{c.name}</a>, {c.region}</span>
                <FromAgent>{c.note}</FromAgent>
              </div>
            ))}
          </Panel>
        </div>
        <div className="hx-stack">
        {need && (
          <Panel
            title="Autopilot"
            meta={
              <label className="hx-check">
                <input type="checkbox" role="switch" className="hx-switch" checked={pilot?.on ?? false} onChange={(e) => toggle(e.target.checked)} />
                {pilot?.on ? 'On' : 'Off'}
              </label>
            }
          >
            <p className="hx-ink-2">
              {pilot?.on
                ? pilot.busy ? <span className="hx-row"><span className="hx-spinner" />Working …</span> : `Next round in ${left ?? '…'} s`
                : `Turn it on to keep searching in ${need.region} until the monthly budget is spent.`}
            </p>
            {pilot?.on && <p className="hx-ink-2">{pilot.rounds_last_hour} of {pilot.max_per_hour} rounds this hour</p>}
            {pilot?.last && <FromAgent><b>{pilot.last.label}.</b> {pilot.last.why}</FromAgent>}
          </Panel>
        )}
        <SucheKanaele needId={need?.id} />
        </div>
      </div>
      <h2>Everything the search found, with scores</h2>
      <SucheDaten />
    </Page>
  )
}
