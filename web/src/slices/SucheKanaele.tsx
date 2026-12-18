import { PlatformName } from '../platforms/Platform'
import { Fragment, useState } from 'react'
import { ChevronDown, ChevronRight, Megaphone, Sparkles } from 'lucide-react'
import { euro, useItems, type Channel } from '../api'
import { Badge, FromAgent, Panel } from '../ui'

const states: Record<Channel['status'], [string, string]> = {
  organisch: ['ok', 'Running, free'], empfohlen: ['violet', 'Recommended'], wartet: ['warning', 'Needs budget'],
  aktiv: ['info', 'Active'], abgelehnt: ['', 'Not chosen'],
}

/** Über welche Kanäle der Agent Leute für den Bedarf erreichen will, was das kostet und bringt. Für die Suche-Seite. */
export function SucheKanaele({ needId }: { needId?: string }) {
  const all = useItems('channels').filter((c) => !needId || c.need_id === needId)
  const last = all.at(-1)?.plan_id
  const channels = all.filter((c) => c.plan_id === last)
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const plan = () => {
    if (!needId) return
    setBusy(true)
    fetch('/api/suche/channels/plan', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ need_id: needId }) })
      .finally(() => setBusy(false))
  }
  const paid = channels.filter((c) => c.paid && c.status !== 'abgelehnt')

  return (
    <div className="channels">
    <Panel
      title="Where to advertise"
      meta={
        <span className="hx-row">
          {paid.length > 0 && <span className="hx-ink-2">paid {euro(paid.reduce((s, c) => s + c.cost_eur, 0))}</span>}
          <button className="hx-btn hx-btn--sm" disabled={!needId || busy} onClick={plan}>
            {busy ? <span className="hx-spinner" /> : <Megaphone size={15} />}{channels.length ? 'Plan again' : 'Plan channels'}
          </button>
        </span>
      }
    >
      {channels.length === 0 && <p className="hx-ink-2">No plan yet. The agent compares channels by cost and expected replies.</p>}
      {channels.length > 0 && (
        <table className="hx-table">
          <thead><tr><th>Channel</th><th className="hx-num">Cost</th><th className="hx-num">Replies</th></tr></thead>
          <tbody>
            {channels.map((c) => (
              <Fragment key={c.id}>
                <tr onClick={() => setOpen(open === c.id ? null : c.id)} className="clickable">
                  <td>
                    <span className="hx-row">
                      {open === c.id ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
                      <span className="hx-cell-lines">
                        <span className="strong ws-normal"><PlatformName>{c.name}</PlatformName></span>
                        <span className="hx-cell-sub">{c.weeks} {c.weeks === 1 ? 'week' : 'weeks'}</span>
                        <span><Badge tone={states[c.status][0]}>{c.status === 'empfohlen' && <Sparkles size={14} />}{states[c.status][1]}</Badge></span>
                      </span>
                    </span>
                  </td>
                  <td className="hx-num">
                    <span className="hx-cell-lines">
                      <span>{c.paid ? euro(c.cost_eur) : 'Free'}</span>
                      {c.cost_per_application_eur > 0 && <span className="hx-cell-sub">{euro(c.cost_per_application_eur)} each</span>}
                    </span>
                  </td>
                  <td className="hx-num">~{c.expected_applications}</td>
                </tr>
                {open === c.id && (
                  <tr>
                    <td colSpan={3} className="ws-normal">
                      <div className="hx-stack">
                        <FromAgent>{c.why}</FromAgent>
                        {c.ad_text && <FromAgent><b>Ad text:</b> {c.ad_text}</FromAgent>}
                        <span className="hx-ink-2">{c.source}</span>
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
    </div>
  )
}
