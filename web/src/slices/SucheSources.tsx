import { PlatformName } from '../platforms/Platform'
import { Plus, RefreshCw, Search, ShieldCheck, Sparkles } from 'lucide-react'
import { useState } from 'react'
import { update, useItems, type RuleEvidence, type SourceRule } from '../api'
import { Badge, Panel } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

/** Source rules: management says which sources and channels are preferred, have a deal, or are blocked. Every agent follows them, with evidence. */

const KIND_TONE: Record<SourceRule['kind'], string> = { prefer: 'ok', block: 'critical', allow: 'info' }
const STANCE_TONE: Record<RuleEvidence['stance'], string> = { for: 'ok', against: 'warning', neutral: '' }
const TYPE_LABEL: Record<RuleEvidence['type'], string> = {
  own_outcomes: 'Our data', regional_benchmark: 'Region', study: 'Study', competitor: 'Competitors', human: 'Management',
}
const EMPTY = { pattern: '', kind: 'prefer' as SourceRule['kind'], deal: '', cost_factor: '1', reason: '' }

function Evidence({ items }: { items: RuleEvidence[] }) {
  if (!items.length) return <span className="hx-cell-sub">No evidence yet.</span>
  return (
    <ul className="hx-stack">
      {items.map((e, i) => (
        <li key={i} className="hx-cell-sub">
          <Badge tone={STANCE_TONE[e.stance]}>{TYPE_LABEL[e.type]} {e.stance}</Badge> {e.claim}
          {e.quote && <> „{e.quote}“</>}
          {e.url && <> <a className="hx-link" href={e.url} target="_blank" rel="noopener">source</a></>}
          {e.date && <> ({e.date})</>}
        </li>
      ))}
    </ul>
  )
}

export default function SourceRules() {
  const rules = useItems('source_rules')
  const action = useAction()
  const [text, setText] = useState('')
  const [form, setForm] = useState(EMPTY)
  const [open, setOpen] = useState<string | null>(null)
  const [result, setResult] = useState('')

  const fromText = () => action.run('text', async () => {
    const r = (await postJson('/api/suche/source-rules/from-text', { text }, 60000)) as SourceRule
    setText('')
    setResult(`New rule: ${r.kind} ${r.pattern}${r.deal ? `, ${r.deal}` : ''}`)
    setOpen(r.id)
  })
  const add = () => action.run('add', async () => {
    const r = (await postJson('/api/suche/source-rules', { ...form, cost_factor: Number(form.cost_factor) || 1, by: 'human', active: true })) as SourceRule
    setForm(EMPTY)
    setResult(`New rule: ${r.kind} ${r.pattern}`)
    setOpen(r.id)
  })

  return (
    <Panel title="Source rules" meta={<span className="hx-ink-2">{rules.filter((r) => r.active).length} active</span>}>
      <p className="hx-ink-2">Tell the agents which job boards, channels and places to prefer, which have a deal, and which to avoid. Channel plans, sourcing and trust checks follow them; the agents show the evidence for and against each rule.</p>
      <form className="hx-row" onSubmit={(e) => { e.preventDefault(); if (text.trim()) fromText() }}>
        <input className="hx-input grow" value={text} placeholder="We have a deal with JobStreet, 20 % off until March"
          onChange={(e) => setText(e.target.value)} />
        <button className="hx-btn hx-btn--sm" disabled={action.busy !== null || !text.trim()}>
          {action.busy === 'text' ? <span className="hx-spinner" /> : <Sparkles size={14} />}{action.busy === 'text' ? 'Reading…' : 'Add from sentence'}</button>
      </form>
      <details>
        <summary className="hx-cell-sub">Or fill in a form</summary>
        <form className="hx-stack" onSubmit={(e) => { e.preventDefault(); add() }}>
          <label className="hx-field"><span className="hx-label">Source or channel</span>
            <input className="hx-input" required value={form.pattern} placeholder="JobStreet, indeed, facebook" onChange={(e) => setForm({ ...form, pattern: e.target.value })} /></label>
          <label className="hx-field"><span className="hx-label">Rule</span>
            <select className="hx-select" value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value as SourceRule['kind'] })}>
              <option value="prefer">Prefer</option><option value="allow">Allow</option><option value="block">Block</option></select></label>
          <label className="hx-field"><span className="hx-label">Deal</span>
            <input className="hx-input" value={form.deal} placeholder="20 % discount until March" onChange={(e) => setForm({ ...form, deal: e.target.value })} /></label>
          <label className="hx-field"><span className="hx-label">Cost factor</span>
            <input className="hx-input" type="number" step="0.05" min="0" value={form.cost_factor} onChange={(e) => setForm({ ...form, cost_factor: e.target.value })} /></label>
          <label className="hx-field"><span className="hx-label">Reason</span>
            <input className="hx-input" value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} /></label>
          <button className="hx-btn hx-btn--sm self-start" disabled={action.busy !== null}>
            {action.busy === 'add' ? <span className="hx-spinner" /> : <Plus size={14} />}Add rule</button>
        </form>
      </details>
      <ActionError error={action.error} />
      {result && <p className="hx-cell-sub">{result}</p>}
      {rules.length === 0 && <p className="hx-ink-2">No source rules yet. Agents use every source and judge it by its results.</p>}
      {[...rules].reverse().map((r) => (
        <div key={r.id} className="hx-stack">
          <div className="hx-row">
            <span className="hx-cell-lines">
              <span className="strong"><Badge tone={KIND_TONE[r.kind]}>{r.kind}</Badge> <PlatformName>{r.pattern}</PlatformName>{r.deal ? `, ${r.deal}` : ''}{r.cost_factor !== 1 ? `, cost ×${r.cost_factor}` : ''}</span>
              <span className="hx-cell-sub">{r.by === 'agent' ? 'Proposed by Search Lead' : 'Set by management'}{r.reason ? `: ${r.reason}` : ''}, confidence {Math.round(r.confidence * 100)} %
                {r.by === 'agent' && !r.active && r.decision_id ? ', waiting for your decision' : ''}</span>
            </span>
            <span className="hx-spacer" />
            <button className="hx-btn hx-btn--ghost hx-btn--sm" onClick={() => setOpen(open === r.id ? null : r.id)}>
              <ShieldCheck size={14} />Evidence ({r.evidence.length})</button>
            <button className="hx-btn hx-btn--sm" aria-pressed={r.active} disabled={action.busy !== null}
              onClick={() => action.run(`on-${r.id}`, () => update('source_rules', r.id, { active: !r.active }))}>{r.active ? 'On' : 'Off'}</button>
          </div>
          {open === r.id && (
            <div className="hx-stack">
              <Evidence items={r.evidence} />
              <span className="hx-row">
                <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={action.busy !== null}
                  onClick={() => action.run(`ev-${r.id}`, () => postJson(`/api/suche/source-rules/${r.id}/evidence`))}>
                  {action.busy === `ev-${r.id}` ? <span className="hx-spinner" /> : <RefreshCw size={14} />}Check our data</button>
                <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={action.busy !== null}
                  onClick={() => action.run(`re-${r.id}`, () => postJson(`/api/suche/source-rules/${r.id}/research`, {}, 90000))}>
                  {action.busy === `re-${r.id}` ? <span className="hx-spinner" /> : <Search size={14} />}{action.busy === `re-${r.id}` ? 'Researching…' : 'Find a study'}</button>
              </span>
            </div>
          )}
        </div>
      ))}
    </Panel>
  )
}
