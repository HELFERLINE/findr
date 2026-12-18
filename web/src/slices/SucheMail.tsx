import { Check, Mail, Send, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { update, useItems, type OutboxMail } from '../api'
import { Badge, FromAgent, Panel } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

/** Outbox (drafts to read, edit, approve or discard) and inbox (mails classified by the Mailroom). Nothing leaves without approval. */

const statusTone: Record<OutboxMail['status'], string> = { draft: 'warning', approved: 'info', sent: 'ok', failed: 'serious' }
const catTone: Record<string, string> = { application: 'ok', reply: 'info', question: 'violet', scheduling: 'info', spam: 'critical', other: '', '': '' }

function Draft({ m, smtp }: { m: OutboxMail; smtp: boolean }) {
  const [edit, setEdit] = useState(false)
  const [body, setBody] = useState(m.body)
  const action = useAction()
  const save = () => action.run('save', async () => { await update('outbox', m.id, { body }); setEdit(false) })
  const approve = () => action.run('approve', async () => {
    if (body !== m.body) await update('outbox', m.id, { body })
    await update('outbox', m.id, { status: 'approved', reason: smtp ? 'Approved, sending via SMTP' : 'Approved. Not sent: no mail account connected' })
    if (smtp) await postJson(`/api/suche/email/outbox/${m.id}/send`)
  })
  const discard = () => action.run('discard', () => update('outbox', m.id, { status: 'failed', reason: 'Discarded by a human' }))
  const send = () => action.run('send', () => postJson(`/api/suche/email/outbox/${m.id}/send`))
  return (
    <li className="hx-stack" style={{ borderTop: '1px solid var(--hair)', paddingTop: 'var(--sp-3)' }}>
      <span className="hx-row">
        <span className="hx-cell-lines grow">
          <span className="strong">{m.subject || '(no subject)'}</span>
          <span className="hx-cell-sub">To {m.to}, {m.campaign || m.created_by}{m.reason ? `, ${m.reason}` : ''}</span>
        </span>
        <Badge tone={statusTone[m.status]}>{m.status}</Badge>
      </span>
      {edit
        ? <textarea className="hx-textarea" rows={6} value={body} onChange={(e) => setBody(e.target.value)} />
        : <p className="hx-ink-2 ws-pre-wrap">{body.slice(0, 600)}</p>}
      <span className="hx-row">
        {m.status === 'draft' && (
          <>
            <button className="hx-btn hx-btn--sm" onClick={() => (edit ? save() : setEdit(true))} disabled={!!action.busy}>{edit ? 'Save text' : 'Edit'}</button>
            <button className="hx-btn hx-btn--primary hx-btn--sm" onClick={approve} disabled={!!action.busy}>
              {action.busy === 'approve' ? <span className="hx-spinner" /> : <Check size={14} />}Approve
            </button>
            <button className="hx-btn hx-btn--ghost hx-btn--sm" onClick={discard} disabled={!!action.busy}><Trash2 size={14} />Discard</button>
          </>
        )}
        {m.status === 'approved' && (smtp
          ? <button className="hx-btn hx-btn--sm" onClick={send} disabled={!!action.busy}><Send size={14} />Send</button>
          : <span className="hx-cell-sub">Approved. Sending needs an e-mail connection (SMTP) under Integrations.</span>)}
      </span>
      <ActionError error={action.error} />
    </li>
  )
}

export function SucheOutbox() {
  const outbox = useItems('outbox')
  const followups = useItems('followups')
  const connections = useItems('connections')
  const smtp = connections.some((c) => c.kind === 'email' && c.status === 'ok')
  const drafts = outbox.filter((m) => m.status === 'draft')
  const fuDrafts = followups.filter((f) => f.status === 'draft' && f.rule !== 'appointment')
  const [all, setAll] = useState(false)
  const shown = (all ? outbox : drafts).toReversed().slice(0, all ? 20 : 8)
  const fu = useAction()
  return (
    <Panel title="Outbox" meta={<span className="hx-row"><Badge tone="warning">{drafts.length} {drafts.length === 1 ? 'draft' : 'drafts'}</Badge>{!smtp && <Badge tone="">not sending</Badge>}</span>}>
      <p className="hx-ink-2">Mails the agents wrote.</p>
      <button className="hx-btn hx-btn--ghost hx-btn--sm self-start" onClick={() => setAll(!all)}>{all ? 'Show drafts only' : `Show all ${outbox.length}`}</button>
      {shown.length === 0 && <p className="hx-ink-2">No drafts right now.</p>}
      <ul className="hx-stack">{shown.map((m) => <Draft key={m.id} m={m} smtp={smtp} />)}</ul>
      {fuDrafts.length > 0 && (
        <>
          <span className="strong">Follow-up drafts ({fuDrafts.length})</span>
          <ul className="hx-stack">
            {fuDrafts.toReversed().slice(0, 5).map((f) => (
              <li key={f.id} className="hx-row">
                <span className="hx-cell-lines grow">
                  <span>{f.text.slice(0, 160)}</span>
                  <span className="hx-cell-sub">{f.rule.replaceAll('_', ' ')}, {f.channel}, {f.why.slice(0, 100)}</span>
                </span>
                <button className="hx-btn hx-btn--sm" disabled={!!fu.busy} onClick={() => fu.run(`a${f.id}`, () => update('followups', f.id, { status: 'done' }))}><Check size={14} />Approve</button>
                <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!fu.busy} onClick={() => fu.run(`d${f.id}`, () => update('followups', f.id, { status: 'cancelled' }))}>Discard</button>
              </li>
            ))}
          </ul>
          <ActionError error={fu.error} />
        </>
      )}
    </Panel>
  )
}

export function SucheInbox() {
  const emails = useItems('emails')
  const action = useAction()
  const demo = () => action.run('demo', () => postJson('/api/suche/email/demo', {}, 60000))
  return (
    <Panel title="Inbox" meta={<span className="hx-row"><Badge tone="violet">{emails.length} mails</Badge>
      <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!action.busy} onClick={demo}>
        {action.busy ? <span className="hx-spinner" /> : <Mail size={14} />}{action.busy ? 'Reading...' : 'Read 6 mails'}
      </button></span>}>
      <ActionError error={action.error} />
      {emails.length === 0 && <p className="hx-ink-2">No mails yet. Connect an inbox under Integrations or read the 6 mails of Flinkbox.</p>}
      <ul className="hx-stack">
        {emails.toReversed().slice(0, 8).map((e) => (
          <li key={e.id} className="hx-cell-lines">
            <span className="hx-row"><Badge tone={catTone[e.category] ?? ''}>{e.category || 'new'}</Badge><span className="strong">{e.subject || '(no subject)'}</span></span>
            <span className="hx-cell-sub">From {e.from_name || e.from_addr}{e.related_kind ? `, linked to ${e.related_kind.replace(/s$/, '')}` : ', not linked'}, {e.status}</span>
            {e.summary && <FromAgent>{e.summary}</FromAgent>}
            {e.red_flags.length > 0 && <span className="hx-row">{e.red_flags.map((f) => <Badge key={f} tone="critical">{f}</Badge>)}</span>}
          </li>
        ))}
      </ul>
    </Panel>
  )
}
