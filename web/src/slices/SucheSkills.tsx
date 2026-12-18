import { MessageSquare, RotateCcw, Sparkles, Wrench } from 'lucide-react'
import { useEffect, useState } from 'react'
import { update, useItems } from '../api'
import { Badge, FromAgent } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

/** Per agent: performance review with optional feedback, skills (active, proposed), install from the library, rollback. */

type Lib = { key: string; agent: string; name: string; description: string }
type Review = { text: string; how: string; proposals: { id: string; name: string; why: string; source: string }[] }
const statusTone = { active: 'ok', proposed: 'warning', retired: '', rejected: 'serious' } as const

export function SucheSkills({ agents, region, part }: { agents: { agent: string; name: string }[]; region: string; part: 'review' | 'skills' }) {
  const skills = useItems('skills')
  const [lib, setLib] = useState<Lib[]>([])
  const [agent, setAgent] = useState('sourcer')
  const [feedback, setFeedback] = useState('')
  const [review, setReview] = useState<Review | null>(null)
  const [pick, setPick] = useState('')
  const action = useAction()
  useEffect(() => {
    fetch('/api/suche/hirn/skills').then((r) => (r.ok ? r.json() : { library: [] })).then((d) => setLib(d.library ?? [])).catch(() => setLib([]))
  }, [])
  const workers = agents.filter((a) => a.agent !== 'chef')
  const mine = skills.filter((s) => s.agent === agent && s.status !== 'retired' && s.status !== 'rejected')
  const installed = new Set(skills.filter((s) => s.agent === agent && (s.status === 'active' || s.status === 'proposed')).map((s) => s.name))
  const options = lib.filter((x) => !installed.has(x.name)).sort((a, b) => Number(b.agent === agent) - Number(a.agent === agent))
  const runReview = () => action.run('review', async () => {
    setReview((await postJson('/api/suche/hirn/review', { agent, feedback, region }, 90000)) as Review)
  })
  const install = () => pick && action.run('install', async () => { await postJson('/api/suche/hirn/skills/install', { agent, name: pick }); setPick('') })
  return (
    <div className="hx-stack">
      <label className="hx-field"><span className="hx-label">Agent</span>
        <select className="hx-select" value={agent} onChange={(e) => { setAgent(e.target.value); setReview(null) }}>
          {workers.map((a) => <option key={a.agent} value={a.agent}>{a.name}</option>)}
        </select></label>
      {part === 'review' && <>
        <label className="hx-field"><span className="hx-label">What should change? (optional)</span>
          <textarea className="hx-textarea" rows={2} value={feedback} placeholder="Fewer single profiles, more student and cycling communities." onChange={(e) => setFeedback(e.target.value)} /></label>
        <button className="hx-btn hx-btn--primary self-start" disabled={!!action.busy} onClick={runReview}>
          {action.busy === 'review' ? <span className="hx-spinner" /> : <MessageSquare size={16} />}{action.busy === 'review' ? 'Reviewing …' : 'Review this agent'}
        </button>
        {review && <FromAgent>{review.text}</FromAgent>}
      </>}
      {part === 'skills' && <span className="hx-row">
        <select className="hx-select" aria-label="Skill from the library" value={pick} onChange={(e) => setPick(e.target.value)}>
          <option value="">Pick a skill …</option>
          {options.map((x) => <option key={x.key} value={x.name}>{x.name}{x.agent !== agent ? ` (for ${agents.find((a) => a.agent === x.agent)?.name ?? 'another agent'})` : ''}</option>)}
        </select>
        <button className="hx-btn" disabled={!pick || !!action.busy} onClick={install}><Wrench size={16} />Install</button>
      </span>}
      <ActionError error={action.error} />
      <ul className="hx-stack">
        {mine.map((s) => (
          <li key={s.id} className="hx-row">
            <Badge tone={statusTone[s.status]}>{s.status}</Badge>
            <span className="hx-cell-lines grow">
              <span className="strong">{s.name} <span className="hx-ink-2">v{s.version}, {s.source}</span></span>
              <span className="hx-cell-sub ai"><Sparkles size={12} /><span>{(s.why || s.description).slice(0, 160)}</span></span>
            </span>
            {s.status === 'proposed' && s.decision_id && (
              <>
                <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!action.busy} onClick={() => action.run(`ok${s.id}`, () => update('decisions', s.decision_id!, { chosen: 0 }))}>Approve</button>
                <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!action.busy} onClick={() => action.run(`no${s.id}`, () => update('decisions', s.decision_id!, { chosen: 1 }))}>Reject</button>
              </>
            )}
            {s.status === 'active' && (
              <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={!!action.busy} onClick={() => action.run(`rb${s.id}`, () => postJson(`/api/suche/hirn/skills/${s.id}/rollback`))}>
                <RotateCcw size={14} />Rollback
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
