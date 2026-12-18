import { Check, Plus, Sparkles } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useItems, type Insight } from '../api'
import { Badge, Panel } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

/** Data page: what the analyst found in the connected company database, each with a suggested hiring goal. */

const kinds: Record<Insight['kind'], [string, string]> = {
  trend: ['ok', 'Trend'], seasonality: ['info', 'Season'], weather: ['teal', 'Weather'], peak_hours: ['violet', 'Peak hours'],
  coverage_gap: ['warning', 'Coverage'], partner_gap: ['accent', 'Partners'], churn: ['serious', 'Churn'], source_quality: ['serious', 'Sources'],
}
type Status = { running: boolean; last_run: number | null; error: string; connection: string; count: number }

export function SucheInsights() {
  const insights = useItems('insights')
  const plans = useItems('plans')
  const action = useAction()
  const [status, setStatus] = useState<Status | null>(null)
  const [open, setOpen] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    const load = () => fetch('/api/suche/insights/status').then((r) => (r.ok ? r.json() : null)).then((s) => alive && setStatus(s)).catch(() => {})
    load()
    const t = setInterval(load, status?.running ? 2000 : 15000)
    return () => { alive = false; clearInterval(t) }
  }, [status?.running])

  const run = () => action.run('run', async () => {
    await postJson('/api/suche/insights/run', {})
    setStatus((s) => (s ? { ...s, running: true } : s))
  })
  const plan = (i: Insight) => action.run(i.id, () => postJson('/api/plans', {
    text: i.suggested_goal!.text, region: i.suggested_goal!.region || i.region, role: i.suggested_goal!.role, start: i.suggested_goal!.start,
  }))
  const planned = new Set(plans.map((p) => p.text))
  const shown = insights.toSorted((a, b) => b.confidence - a.confidence)
  const running = status?.running || action.busy === 'run'

  return (
    <Panel title="What your data says"
      meta={<span className="hx-row">
        {status?.connection && <span className="hx-ink-2">{status.connection}</span>}
        <button className="hx-btn hx-btn--sm" onClick={run} disabled={running}>
          {running ? <span className="hx-spinner" /> : <Sparkles size={14} />}{running ? 'Reading the data...' : insights.length ? 'Read again' : 'Read company data'}
        </button>
      </span>}>
      <ActionError error={action.error || status?.error || ''} />
      {shown.length === 0 && !running && <p className="hx-ink-2">Connect a company database (or Flinkbox) and the analyst reads it: trends, peaks, weather, unfilled shifts, early churn, partner gaps.</p>}
      {shown.length > 0 && (
        <table className="hx-table">
          <thead><tr><th>Finding</th><th>Suggested goal</th><th /></tr></thead>
          <tbody>
            {shown.map((i) => {
              const g = i.suggested_goal
              const done = g ? planned.has(g.text) : false
              return (
                <tr key={i.id} onClick={() => setOpen(open === i.id ? null : i.id)} className="clickable">
                  <td>
                    <span className="hx-cell-lines">
                      <span className="hx-row"><Badge tone={kinds[i.kind]?.[0] ?? ''}>{kinds[i.kind]?.[1] ?? i.kind}</Badge><span className="strong">{i.title}</span></span>
                      <span className="hx-cell-sub">{[i.place, i.region].filter(Boolean).join(', ') || 'All cities'}{i.how === 'grok' ? ', found by Grok' : ''}</span>
                      {open === i.id && <span className="hx-ink-2">{i.detail}</span>}
                    </span>
                  </td>
                  <td className="hx-ink-2">{g ? g.text : '–'}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    {g && g.count > 0 && (done
                      ? <Badge tone="ok"><Check size={14} />Planned</Badge>
                      : <button className="hx-btn hx-btn--sm" disabled={action.busy === i.id} onClick={() => plan(i)}>
                          {action.busy === i.id ? <span className="hx-spinner" /> : <Plus size={14} />}Plan it
                        </button>)}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
    </Panel>
  )
}
