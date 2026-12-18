import { Check, FileCheck } from 'lucide-react'
import { useItems, type Onboarding } from '../api'
import { Badge, Panel } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

/** Running onboardings: steps with status, missing documents, Unity actions and check-ins. */

const stepTone = { done: 'ok', pending: '', blocked: 'warning', waiting: 'info' } as const
const obTone = { running: 'violet', blocked: 'warning', done: 'ok', left: 'serious' } as const
const DOCS: Record<string, string> = {
  id: 'ID', work_permit: 'Work permit', bank_account: 'Bank account (IBAN)', social_security: 'Social security number',
  driving_licence: 'Driving licence', paramedic_certificate: 'Paramedic certificate', trade_certificate: 'Trade certificate',
}

function missing(o: Onboarding): string[] {
  const wanted = o.steps.filter((s) => s.type === 'collect_documents').flatMap((s) => (s.action || '').split(',').map((d) => d.trim()).filter(Boolean))
  return wanted.filter((d) => !o.documents[d])
}

function Card({ o }: { o: Onboarding }) {
  const action = useAction()
  const docs = missing(o)
  const last = o.checkins.at(-1)
  return (
    <li className="hx-stack" style={{ borderTop: '1px solid var(--hair)', paddingTop: 'var(--sp-3)' }}>
      <span className="hx-row">
        <span className="hx-cell-lines grow">
          <span className="strong">{o.name}, {o.role}</span>
          <span className="hx-cell-sub">{o.company}, {o.region}, from {o.source}</span>
        </span>
        <Badge tone={obTone[o.status]}>{o.status}</Badge>
      </span>
      <ul className="hx-stack">
        {o.steps.map((s, i) => (
          <li key={i} className="hx-row">
            <Badge tone={stepTone[s.status]}>{s.status === 'done' && <Check size={12} />}{s.status}</Badge>
            <span className="hx-cell-lines"><span>{s.label}</span>{(s.detail || s.action) && <span className="hx-cell-sub">{(s.detail || s.action).slice(0, 140)}</span>}</span>
          </li>
        ))}
      </ul>
      {docs.length > 0 && (
        <span className="hx-row wrap">
          <span className="hx-cell-sub">Missing:</span>
          {docs.map((d) => (
            <button key={d} className="hx-btn hx-btn--sm" disabled={!!action.busy} onClick={() => action.run(d, () => postJson(`/api/suche/onboarding/${o.id}/document`, { doc: d, value: 'received' }))}>
              {action.busy === d ? <span className="hx-spinner" /> : <FileCheck size={14} />}Mark {DOCS[d] ?? d.replaceAll('_', ' ')} received
            </button>
          ))}
        </span>
      )}
      <span className="hx-row">
        <span className="hx-cell-sub">{last ? `Check-in day ${last.day}: ${last.rating ?? '–'} stars, ${last.shifts} shifts, ${last.no_shows} no-shows, risk ${last.risk || 'none'}` : 'No check-in yet'}</span>
        <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!action.busy} onClick={() => action.run('checkin', () => postJson(`/api/suche/onboarding/${o.id}/checkin?day=${last ? (last.day < 30 ? 30 : 90) : 7}`))}>
          Run check-in day {last ? (last.day < 30 ? 30 : 90) : 7}
        </button>
      </span>
      <ActionError error={action.error} />
    </li>
  )
}

export function SucheOnboarding() {
  const obs = useItems('onboardings')
  const running = obs.filter((o) => o.status === 'running' || o.status === 'blocked').length
  return (
    <Panel title="Onboarding" meta={<Badge tone="violet">{running} of {obs.length} running</Badge>}>
      <p className="hx-ink-2">Hired people on their way to the first shift: documents, records in the company system (Unity), welcome, check-ins on day 7, 30 and 90.</p>
      {obs.length === 0 && <p className="hx-ink-2">No onboarding running. It starts by itself when a hire decision says yes.</p>}
      <ul className="hx-stack">{obs.toReversed().slice(0, 4).map((o) => <Card key={o.id} o={o} />)}</ul>
    </Panel>
  )
}
