import { PlatformName } from '../platforms/Platform'
import { useEffect, useMemo, useRef, useState, type ComponentType } from 'react'
import { BrainCircuit, ClipboardList, ExternalLink, Mail, Radar, Repeat, ShieldCheck, Sparkles, UserCheck, Users, Video, X } from 'lucide-react'
import { useItems, type Candidate, type TalentPool } from '../api'
import { Page } from '../ui'
import './pipeline.css'

/** Who does the work. One icon per agent, the same on the strip, the cards and the story. */
type Who = 'scout' | 'sourcer' | 'mailroom' | 'followup' | 'checker' | 'interviewer' | 'you' | 'onboarding' | 'learning'
const WHO: Record<Who, { name: string; icon: ComponentType<{ size?: number }>; human?: boolean }> = {
  scout: { name: 'Scout & Analyst', icon: Radar },
  sourcer: { name: 'Sourcer', icon: Users },
  mailroom: { name: 'Mailroom', icon: Mail },
  followup: { name: 'Follow-up', icon: Repeat },
  checker: { name: 'Checker', icon: ShieldCheck },
  interviewer: { name: 'Interviewer', icon: Video },
  you: { name: 'You', icon: UserCheck, human: true },
  onboarding: { name: 'Onboarding', icon: ClipboardList },
  learning: { name: 'Learning', icon: BrainCircuit },
}

type Col = 'found' | 'contacted' | 'replied' | 'screened' | 'invited' | 'interviewed' | 'decision' | 'hired' | 'onboarding' | 'active' | 'left' | 'rejected' | 'on_hold'
const COLS: { key: Col; name: string; who: Who; next: string }[] = [
  { key: 'found', name: 'Found', who: 'sourcer', next: 'Write to them' },
  { key: 'contacted', name: 'Contacted', who: 'followup', next: 'Wait for a reply, nudge once' },
  { key: 'replied', name: 'Replied', who: 'mailroom', next: 'Check the reply' },
  { key: 'screened', name: 'Screened', who: 'checker', next: 'Invite to an interview' },
  { key: 'invited', name: 'Invited', who: 'interviewer', next: 'Hold the interview' },
  { key: 'interviewed', name: 'Interviewed', who: 'interviewer', next: 'Ask you to decide' },
  { key: 'decision', name: 'Decision', who: 'you', next: 'Hire or not' },
  { key: 'hired', name: 'Hired', who: 'onboarding', next: 'Start onboarding' },
  { key: 'onboarding', name: 'Onboarding', who: 'onboarding', next: 'Papers, gear, first shift' },
  { key: 'active', name: 'Active', who: 'learning', next: 'Check in, learn what worked' },
  { key: 'left', name: 'Left', who: 'learning', next: 'Learn why, maybe rehire later' },
]
const SIDE: { key: Col; name: string; who: Who; next: string }[] = [
  { key: 'rejected', name: 'Rejected', who: 'learning', next: 'Kept in talent memory' },
  { key: 'on_hold', name: 'On hold', who: 'followup', next: 'Ask again later' },
]
const ALL = [...COLS, ...SIDE]

/** The "How Findr works" strip: each stage, its agent, the columns it covers. */
const STAGES: { who: Who[]; label: string; cols: Col[] }[] = [
  { who: ['scout'], label: 'Spots the need', cols: [] },
  { who: ['sourcer'], label: 'Finds people and places', cols: ['found'] },
  { who: ['mailroom', 'followup'], label: 'Writes and follows up', cols: ['contacted', 'replied'] },
  { who: ['checker'], label: 'Checks the facts', cols: ['screened'] },
  { who: ['interviewer'], label: 'Holds the interview', cols: ['invited', 'interviewed'] },
  { who: ['you'], label: 'You decide', cols: ['decision'] },
  { who: ['onboarding'], label: 'Gets them started', cols: ['hired', 'onboarding'] },
  { who: ['learning'], label: 'Learns from the result', cols: ['active', 'left', 'rejected', 'on_hold'] },
]

type Card = { id: string; kind: 'pool' | 'person'; col: Col; name: string; role: string; region: string; need: string | null; source: string; url: string; score: string; at: number }
type Event = { at: number; who: Who; text: string; why: string; url?: string; lines?: string[] }

const ago = (at: number) => {
  const s = Math.max(0, Date.now() / 1000 - at)
  return s < 60 ? 'just now' : s < 3600 ? `${Math.round(s / 60)} min ago` : s < 86400 ? `${Math.round(s / 3600)} h ago` : `${Math.round(s / 86400)} d ago`
}
const time = (at: number) => new Date(at * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
const short = (s: string, n = 160) => (s.length > n ? `${s.slice(0, n).trimEnd()}…` : s)
const poolOf = (c: Candidate) => c.source_url.match(/#pool=([\w-]+)/)?.[1]

function useData() {
  const candidates = useItems('candidates')
  const pools = useItems('pools')
  const assessments = useItems('assessments')
  const outbox = useItems('outbox')
  const emails = useItems('emails')
  const followups = useItems('followups')
  const interviews = useItems('interviews')
  const decisions = useItems('decisions')
  const onboardings = useItems('onboardings')
  const talents = useItems('talents')
  const needs = useItems('needs')
  return { candidates, pools, assessments, outbox, emails, followups, interviews, decisions, onboardings, talents, needs }
}
type Data = ReturnType<typeof useData>

function columnOf(c: Candidate, d: Data): Col {
  const ob = d.onboardings.find((o) => o.candidate_id === c.id)
  const talent = d.talents.find((t) => t.candidate_id === c.id)
  if (ob) return ob.status === 'left' ? 'left' : ob.status === 'done' ? 'active' : 'onboarding'
  if (talent?.outcome === 'on_hold') return 'on_hold'
  if (c.stage === 'rejected') return 'rejected'
  if (c.stage === 'hired') return 'hired'
  if (d.decisions.some((x) => x.candidate_id === c.id && x.chosen === null)) return 'decision'
  if (c.stage === 'interviewed' || d.interviews.some((i) => i.candidate_id === c.id && i.status === 'done')) return 'interviewed'
  if (c.stage === 'invited') return 'invited'
  if (d.assessments.some((a) => a.target_kind === 'candidates' && a.target_id === c.id)) return 'screened'
  if (/reply|applied|application/i.test(c.source) || d.emails.some((e) => e.related_kind === 'candidates' && e.related_id === c.id)) return 'replied'
  if (d.outbox.some((m) => m.related === `candidates:${c.id}`)) return 'contacted'
  return 'found'
}

function scoreOf(c: Candidate, d: Data) {
  const i = d.interviews.find((x) => x.candidate_id === c.id && x.score !== null)
  if (i) return `Interview ${i.score}/10`
  const a = d.assessments.find((x) => x.target_kind === 'candidates' && x.target_id === c.id)
  return a ? `Fit ${a.fit}%` : ''
}

function cards(d: Data): Card[] {
  const people: Card[] = d.candidates.map((c) => ({
    id: c.id, kind: 'person', col: columnOf(c, d), name: c.name, role: c.role, region: c.region, need: c.need_id,
    source: c.source, url: c.source_url, score: scoreOf(c, d), at: c.at,
  }))
  const places: Card[] = d.pools.filter((p) => p.status !== 'cold').map((p: TalentPool) => {
    const a = d.assessments.find((x) => x.target_kind === 'pools' && x.target_id === p.id)
    return {
      id: p.id, kind: 'pool', col: p.status === 'found' ? 'found' : 'contacted', name: p.name, role: p.kind === 'uni' ? 'University' : 'Place',
      region: p.region, need: p.need_id, source: p.place || p.region, url: p.url, score: a ? `Fit ${a.fit}%` : p.reach_estimate ? `Reaches ~${p.reach_estimate}` : '', at: p.at,
    }
  })
  return [...people, ...places]
}

/** Everything that happened to one person (or place), oldest first, in plain words. */
function story(card: Card, d: Data): Event[] {
  const ev: Event[] = []
  if (card.kind === 'pool') {
    const p = d.pools.find((x) => x.id === card.id)!
    ev.push({ at: p.at, who: 'sourcer', text: `Found the place “${p.name}”`, why: p.why, url: p.url })
    for (const a of d.assessments.filter((x) => x.target_kind === 'pools' && x.target_id === p.id))
      ev.push({ at: a.at, who: 'checker', text: `Checked it: fit ${a.fit}%, trust ${a.trust}%`, why: a.reasons[0] ?? 'Is this place worth writing to?', lines: a.checklist.map((c) => `${c.status === 'erfuellt' ? '✓' : c.status === 'nicht_erfuellt' ? '✗' : '?'} ${c.item}${c.evidence ? `: ${c.evidence}` : ''}`) })
    if (p.message) ev.push({ at: p.at + 1, who: 'mailroom', text: p.status === 'found' ? 'Drafted a message for them' : 'Message sent', why: short(p.message), url: undefined })
    for (const c of d.candidates.filter((x) => poolOf(x) === p.id)) ev.push({ at: c.at, who: 'mailroom', text: `${c.name} replied from here`, why: 'Every reply becomes a person in the pipeline' })
    return ev.sort((a, b) => a.at - b.at)
  }
  const c = d.candidates.find((x) => x.id === card.id)!
  const pool = d.pools.find((p) => p.id === poolOf(c))
  if (pool) ev.push({ at: pool.at, who: 'sourcer', text: `Found the place “${pool.name}”`, why: short(pool.why), url: pool.url })
  ev.push({ at: c.at, who: 'sourcer', text: `${c.name} came in via ${c.source}`, why: short(c.why, 220), url: c.source_url && !c.source_url.includes('#pool=') ? c.source_url : undefined })
  for (const m of d.outbox.filter((x) => x.related === `candidates:${c.id}`))
    ev.push({ at: m.at, who: m.created_by === 'followup' ? 'followup' : m.campaign.startsWith('onboarding') ? 'onboarding' : 'mailroom', text: `${m.status === 'sent' ? 'Sent' : 'Drafted'} “${m.subject}”`, why: m.reason || short(m.body) })
  for (const e of d.emails.filter((x) => x.related_kind === 'candidates' && x.related_id === c.id))
    ev.push({ at: e.at, who: 'mailroom', text: `Reply: “${e.subject}”`, why: e.summary || short(e.text) })
  for (const f of d.followups.filter((x) => x.target_kind === 'candidates' && x.target_id === c.id))
    ev.push({ at: f.at, who: 'followup', text: `Follow-up by ${f.channel}${f.status === 'draft' ? ' (draft)' : f.status === 'cancelled' ? ' (not needed)' : ''}`, why: f.why })
  for (const a of d.assessments.filter((x) => x.target_kind === 'candidates' && x.target_id === c.id))
    ev.push({ at: a.at, who: 'checker', text: `Checked: fit ${a.fit}%, trust ${a.trust}%`, why: a.reasons[0] ?? 'Does the person match the must-haves?', lines: [...a.checklist.map((k) => `${k.status === 'erfuellt' ? '✓' : k.status === 'nicht_erfuellt' ? '✗' : '?'} ${k.item}${k.evidence ? `: ${k.evidence}` : ''}`), ...a.red_flags.map((r) => `Red flag ${r.flag}: ${r.reason}`)] })
  for (const i of d.interviews.filter((x) => x.candidate_id === c.id)) {
    ev.push({ at: i.at, who: 'interviewer', text: `Invited to an interview with ${i.interviewer_name || 'the interviewer'}`, why: 'The checker found no blocker, so a short video interview comes next', url: `#/call/${i.id}` })
    const asked = d.decisions.filter((x) => x.candidate_id === c.id).map((x) => x.at)
    if (i.status === 'done') ev.push({ at: asked.length ? Math.min(...asked) - 1 : i.at + 2, who: 'interviewer', text: `Interview done${i.score !== null ? `: ${i.score}/10` : ''}`, why: i.summary || 'Answers below', lines: i.answers.map((a) => `${a.ok === true ? '✓' : a.ok === false ? '✗' : '?'} ${a.question}${a.evidence ? `: ${a.evidence}` : ''}`) })
  }
  for (const x of d.decisions.filter((y) => y.candidate_id === c.id)) {
    const chose = x.chosen !== null ? x.options[x.chosen]?.label : null
    ev.push({ at: x.at, who: 'you', text: chose ? `${x.decided_by === 'mandat' ? 'Decided by mandate' : 'You decided'}: ${chose}` : `Waiting for you: ${x.question}`, why: x.reason })
  }
  const ob = d.onboardings.find((o) => o.candidate_id === c.id)
  if (ob) {
    ev.push({ at: ob.started ?? ob.at, who: 'onboarding', text: `Onboarding started at ${ob.company}`, why: 'Hired, so the start gets organised: papers, gear, first shift', lines: ob.steps.map((s) => `${s.status === 'done' ? '✓' : s.status === 'blocked' ? '✗' : '…'} ${s.label}${s.detail ? `: ${s.detail}` : ''}`) })
    for (const k of ob.checkins) ev.push({ at: k.at, who: 'learning', text: `Check-in day ${k.day}${k.rating !== null ? `: rated ${k.rating}/5` : ''}`, why: k.note || `${k.shifts} shifts, ${k.no_shows} no-shows${k.risk ? `, risk ${k.risk}` : ''}` })
    if (ob.outcome) ev.push({ at: ob.done ?? ob.at + 3, who: 'learning', text: ob.status === 'left' ? 'Left' : 'Outcome', why: ob.outcome })
  }
  const t = d.talents.find((x) => x.candidate_id === c.id)
  if (t && (t.outcome === 'rejected' || t.outcome === 'on_hold' || t.outcome === 'no_show' || t.outcome === 'withdrew'))
    ev.push({ at: t.at, who: 'learning', text: `Kept in talent memory: ${t.outcome.replace('_', ' ')}`, why: t.reject_reason || (t.recontact_after ? `Ask again after ${t.recontact_after}` : 'Remembered for the next search') })
  return ev.sort((a, b) => a.at - b.at)
}

const Agent = ({ who, size = 14 }: { who: Who; size?: number }) => {
  const W = WHO[who]
  return <span className="pl-agent" data-human={W.human || undefined} title={W.name}><W.icon size={size} /></span>
}

export default function Pipeline() {
  const d = useData()
  const all = useMemo(() => cards(d), [d.candidates, d.pools, d.assessments, d.outbox, d.emails, d.interviews, d.decisions, d.onboardings, d.talents]) // eslint-disable-line react-hooks/exhaustive-deps
  const [region, setRegion] = useState('')
  const [role, setRole] = useState('')
  const [need, setNeed] = useState('')
  const [stage, setStage] = useState<number | null>(null)
  const [open, setOpen] = useState<Card | null>(null)

  const regions = [...new Set(all.map((c) => c.region).filter(Boolean))].sort()
  const roles = [...new Set(all.filter((c) => c.kind === 'person').map((c) => c.role).filter(Boolean))].sort()
  const shown = all.filter((c) => (!region || c.region === region) && (!role || c.role === role || c.kind === 'pool') && (!need || c.need === need))
  const visible = stage === null ? null : new Set(STAGES[stage].cols)
  const inCol = (k: Col) => shown.filter((c) => c.col === k).sort((a, b) => b.at - a.at)
  const current = open && all.find((c) => c.id === open.id)

  // #pipeline/<id> opens this person or place, once its data is there
  const linked = all.find((c) => c.id === location.hash.split('/')[1])
  const followed = useRef('')
  useEffect(() => {
    const to = location.hash.split('/')[1] ?? ''
    if (to === followed.current || (to && !linked)) return
    followed.current = to
    if (linked) setOpen(linked)
  })

  return (
    <Page title="Pipeline" meta={<span className="hx-ink-2">Every person, where they are, and which agent is on it</span>}
      actions={<span className="pl-filters">
        <select className="hx-select hx-select--sm" value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region"><option value="">All regions</option>{regions.map((r) => <option key={r}>{r}</option>)}</select>
        <select className="hx-select hx-select--sm" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role"><option value="">All roles</option>{roles.map((r) => <option key={r}>{r}</option>)}</select>
        <select className="hx-select hx-select--sm" value={need} onChange={(e) => setNeed(e.target.value)} aria-label="Case"><option value="">All cases</option>{d.needs.map((n) => <option key={n.id} value={n.id}>{n.required} {n.role}, {n.region}</option>)}</select>
      </span>}>
      <nav className="pl-how" aria-label="How Findr works">
        <span className="pl-how__title">How Findr works</span>
        {STAGES.map((s, i) => {
          const n = shown.filter((c) => s.cols.includes(c.col)).length
          return (
            <button key={i} className="pl-how__stage" data-key={i + 1} aria-pressed={stage === i} disabled={!s.cols.length} onClick={() => setStage(stage === i ? null : i)}
              title={s.cols.length ? `Show only: ${s.cols.map((k) => ALL.find((c) => c.key === k)!.name).join(', ')}` : 'Reads your numbers and says how many people you need (see Forecast)'}>
              <span className="pl-how__who">{s.who.map((w) => <Agent key={w} who={w} />)}<span className="hx-spacer" />{s.cols.length > 0 && <span className="hx-count">{n}</span>}</span>
              <span className="pl-how__name">{s.who.map((w) => WHO[w].name).join(' / ')}</span>
              <span className="pl-how__what">{s.label}</span>
            </button>
          )
        })}
      </nav>

      <div className="pl-board">
        <div className="pl-cols">
          {COLS.filter((c) => !visible || visible.has(c.key)).map((c) => <Column key={c.key} col={c} cards={inCol(c.key)} onOpen={setOpen} openId={current?.id} />)}
        </div>
        <div className="pl-side">
          {SIDE.filter((c) => !visible || visible.has(c.key)).map((c) => <Column key={c.key} col={c} cards={inCol(c.key)} onOpen={setOpen} openId={current?.id} />)}
        </div>
      </div>

      {current && <StoryPanel card={current} events={story(current, d)} onClose={() => setOpen(null)} />}
    </Page>
  )
}

function Column({ col, cards, onOpen, openId }: { col: (typeof ALL)[number]; cards: Card[]; onOpen: (c: Card) => void; openId?: string }) {
  return (
    <section className="pl-col">
      <header className="pl-col__head"><span>{col.name}</span><span className="hx-count">{cards.length}</span></header>
      <p className="pl-col__who"><Agent who={col.who} size={12} />{WHO[col.who].name}{WHO[col.who].human ? '' : ' is on it'}</p>
      <div className="pl-col__cards">
        {cards.length === 0 && <p className="pl-col__empty">Nobody here yet</p>}
        {cards.map((c) => (
          <button key={c.id} className="pl-card" data-row aria-pressed={c.id === openId} onClick={() => onOpen(c)}>
            <span className="pl-card__name">{c.kind === 'pool' && <span className="hx-badge" data-tone="info">Place</span>}{c.name}</span>
            <span className="pl-card__sub">{[c.role, c.region].filter(Boolean).join(', ')}</span>
            <span className="pl-card__sub">From <PlatformName>{short(c.source, 48)}</PlatformName></span>
            <span className="pl-card__foot">{c.score && <span className="hx-badge hx-badge--soft" data-tone="violet">{c.score}</span>}<span className="hx-spacer" /><span className="hx-ink-2">{ago(c.at)}</span></span>
            <span className="pl-card__next">Next: {col.next}</span>
          </button>
        ))}
      </div>
    </section>
  )
}

function StoryPanel({ card, events, onClose }: { card: Card; events: Event[]; onClose: () => void }) {
  const col = ALL.find((c) => c.key === card.col)!
  return (
    <aside className="pl-story" aria-label={`Story of ${card.name}`}>
      <header className="pl-story__head">
        <div>
          <h2>{card.name}</h2>
          <p className="hx-ink-2">{[card.role, card.region].filter(Boolean).join(', ')}</p>
        </div>
        <span className="hx-spacer" />
        <button className="hx-btn hx-btn--ghost hx-btn--icon hx-btn--sm" data-key="esc" onClick={onClose} aria-label="Close"><X size={16} /></button>
      </header>
      <p className="pl-story__now"><span className="hx-badge" data-tone="info">{col.name}</span> <Agent who={col.who} />{WHO[col.who].name}: {col.next}</p>
      <ol className="pl-story__list">
        {events.map((e, i) => (
          <li key={i} className="pl-ev">
            <Agent who={e.who} />
            <div className="pl-ev__body">
              <p className="pl-ev__text">{e.text}{e.url && <> <a className="hx-link" href={e.url} target={e.url.startsWith('#') ? undefined : '_blank'} rel="noreferrer"><ExternalLink size={12} /></a></>}</p>
              <p className="pl-ev__meta">{WHO[e.who].name}, {time(e.at)}</p>
              {e.why && <p className="ai pl-ev__why"><Sparkles size={14} /><span>Why: {e.why}</span></p>}
              {e.lines && e.lines.length > 0 && <ul className="pl-ev__lines">{e.lines.slice(0, 8).map((l, j) => <li key={j}>{short(l, 140)}</li>)}</ul>}
            </div>
          </li>
        ))}
      </ol>
    </aside>
  )
}
