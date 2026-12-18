import { useEffect, useState, type ReactNode } from 'react'
import { BookOpen, Calculator, ClipboardCheck, Compass, ListChecks, Mail, Megaphone, MessageSquare, Play, Radar, Receipt, Repeat, Store, Undo2, UserRound, Users, Check, X, FlaskConical, GraduationCap, type LucideIcon } from 'lucide-react'
import { update, useItems, type Driver, type Mission, type Need } from '../api'
import { Frage } from './EntscheidenFrage'
import { Dialog } from './AuswertungTeile'
import { ActionError, postJson, useAction } from './useAction'
import { SucheAufbau, isRunning } from './SucheKaltstart'
import { SucheSkills } from './SucheSkills'
import './auswertung.css'
import './suche.css'

type Agent = { agent: Mission['agent']; name: string; title: string; busy: boolean }
type Door = 'setup' | 'review' | 'skills' | 'runs' | 'log' | 'facts'

const icons: Record<string, LucideIcon> = {
  chef: Compass, scout: Radar, sourcer: Users, pruefer: ClipboardCheck, kanal: Megaphone, researcher: FlaskConical, mailroom: Mail, followup: Repeat, partner: Store, capacity: Calculator,
}
const FIRST = ['scout', 'sourcer', 'kanal', 'pruefer']
const SHOWN = 5

/** What a mission found, short: no brackets, no parts that found nothing, at most two items of a list. */
function found(m: Mission) {
  const parts = m.result.replace(/\s*\([^)]*\)/g, '').split(/[.;]\s+|,\s+(?=\d)/).map((p) => p.trim().replace(/\.$/, '')).filter((p) => p && !/^0 /.test(p))
  if (parts.length === 0) return 'Nothing new'
  const list = parts[0].split(/,\s+/)
  return list.length > 3 ? `${list.slice(0, 2).join(', ')} and ${list.length - 2} more` : parts.slice(0, 2).join(', ')
}

/** Who works now, who handed over to whom, why, and what came back. The line into the working agent moves. */
function Chain({ agents, missions, step, asked, busy }: { agents: Agent[]; missions: Mission[]; step?: { label: string; detail: string }; asked: number; busy: boolean }) {
  const name = (key: string) => agents.find((a) => a.agent === key)?.name ?? key
  const latest = [...new Map(missions.map((m) => [m.agent, m])).values()].filter((m) => m.agent !== 'chef').sort((a, b) => a.at - b.at).slice(-SHOWN)
  const active = latest.find((m) => m.status === 'running') ?? latest.find((m) => m.status === 'queued')
  const lead = !active && (!!step || busy)
  const node = (key: string, title: string, state: string, tip: string, children: ReactNode) => {
    const Icon = key === 'you' ? UserRound : icons[key] ?? Users
    return (
      <li key={key} data-state={state} title={tip}>
        <span className="chain__line" aria-hidden><i /></span>
        <span className="chain__icon"><Icon size={26} /></span>
        <b>{title}</b>
        {children}
      </li>
    )
  }
  return (
    <section className="chain" aria-label="What the agents are doing">
      <h2 aria-live="polite">
        {step ? step.label : active ? `${name(active.agent)} is on it: ${active.goal}` : busy ? 'Search Lead is planning the next round' : asked ? 'The agents need your answer' : latest.length ? 'What each agent did' : 'These agents do the work'}
      </h2>
      <ol>
        {node('chef', name('chef') === 'chef' ? 'Search Lead' : name('chef'), lead ? 'on' : latest.length ? 'done' : 'idle', 'Reads everything the team knows, then decides who does what next.',
          step?.detail && <span>{step.detail}</span>)}
        {latest.length === 0
          ? FIRST.filter((k) => agents.some((a) => a.agent === k)).map((k) => node(k, name(k), 'idle', agents.find((a) => a.agent === k)!.title, null))
          : latest.map((m) => node(m.agent, name(m.agent), m.status === 'done' ? 'done' : m.status === 'failed' ? 'failed' : m === active ? 'on' : 'idle', [m.goal, m.why, m.instructions, m.result].filter(Boolean).join('\n\n'),
              <>
                {m.status === 'done' && <strong>{found(m)}</strong>}
                {m.status === 'failed' && <strong>Did not work</strong>}
              </>))}
        {asked > 0 && !active && !lead && node('you', 'You', 'you', 'The agents carry on as soon as you answer.', <a className="hx-link" href="#entscheiden">{asked === 1 ? 'One question' : `${asked} questions`}</a>)}
      </ol>
    </section>
  )
}

const signed = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n).toLocaleString('en-GB', { maximumFractionDigits: 1 })} %`

/** The Data Researcher threw an idea out: either it was only the general growth, or the company's own orders say otherwise. */
function FalsePattern({ driver: d }: { driver: Driver }) {
  const growth = d.status === 'spurious'
  const raw = growth ? d.raw_pct! : d.expected_pct!, left = d.detrended_pct!
  const bar = (label: string, value: number, kept: boolean) => (
    <div>
      <span>{label}</span>
      <span className="pattern__track"><i data-off={kept ? undefined : ''} style={{ width: `${Math.min(100, (100 * Math.abs(value)) / Math.max(Math.abs(raw), Math.abs(left)))}%` }} /></span>
      <b className="hx-num">{signed(value)}</b>
    </div>
  )
  return (
    <section className="moment" title={d.note}>
      <span className="moment__who"><FlaskConical size={18} />Data Researcher</span>
      <h3>{d.name.split(' (')[0]}: left out of the forecast</h3>
      <div className="pattern">
        {bar(growth ? 'Orders at first glance' : 'You would expect', raw, true)}
        {bar(growth ? 'Without the growth' : 'Your orders show', left, false)}
      </div>
    </section>
  )
}

/** The Search Lead wants to teach an agent something; a human says yes, and can take it back. */
function NewSkill({ agents }: { agents: Agent[] }) {
  const skills = useItems('skills').filter((s) => s.source !== 'human' && s.decision_id)
  const action = useAction()
  const last = (status: string, source?: string) => skills.findLast((x) => x.status === status && (!source || x.source === source))
  const s = last('proposed', 'learned') ?? last('active', 'learned') ?? last('proposed') ?? last('active')
  if (!s) return null
  const who = agents.find((a) => a.agent === s.agent)?.name ?? s.agent
  const answer = (chosen: number) => action.run('answer', () => update('decisions', s.decision_id!, { chosen }))
  return (
    <section className="moment" title={s.instructions}>
      <span className="moment__who"><GraduationCap size={18} />Search Lead</span>
      <h3>{s.status === 'active' ? `${who} learned: ${s.name}` : `Wants to teach the ${who}: ${s.name}`}</h3>
      <p className="hx-ink-2">{s.why}</p>
      <span className="hx-row">
        {s.status === 'proposed' ? <>
          <button className="hx-btn" disabled={!!action.busy} onClick={() => answer(0)} data-key="y" title={`The ${who} follows it from the next task on. You can undo it.`}><Check size={16} />Approve</button>
          <button className="hx-btn hx-btn--ghost" disabled={!!action.busy} onClick={() => answer(1)} data-key="n" title="Nothing changes."><X size={16} />Reject</button>
        </> : <button className="hx-btn" disabled={!!action.busy} onClick={() => action.run('undo', () => postJson(`/api/suche/hirn/skills/${s.id}/rollback`))} data-key="u" title={`The ${who} stops using it from the next task on.`}><Undo2 size={16} />Undo</button>}
      </span>
      <ActionError error={action.error} />
    </section>
  )
}

/** The agents at work, the two moments worth seeing, and one door each for the rest. */
export function SucheAgenten({ region, role, need, search, log }: { region: string; role: string; need?: Need; search: { busy: boolean; start: () => void }; log: ReactNode }) {
  const run = useItems('kaltstarts').at(-1)
  const here = (x: { region: string }) => x.region.toLowerCase() === region.toLowerCase()
  const fresh = isRunning(run) && !run!.need_id
  const missions = useItems('missions').filter((m) => here(m) && !fresh)
  const asked = useItems('decisions').filter((d) => need && d.need_id === need.id && d.chosen === null && d.kind !== 'hire')
  const thrownOut = (d: Driver) => {
    const before = d.status === 'spurious' ? d.raw_pct : d.status === 'contradicted' ? d.expected_pct : null
    return here(d) && !!d.mechanism && before != null && d.detrended_pct != null && Math.abs(before) >= 5 && Math.abs(d.detrended_pct) < Math.abs(before) / 2
  }
  const pattern = useItems('drivers').filter(thrownOut).sort((a, b) => Number(b.status === 'spurious') - Number(a.status === 'spurious') || Math.abs(a.detrended_pct!) - Math.abs(b.detrended_pct!))[0]
  const [agents, setAgents] = useState<Agent[]>([])
  const [brief, setBrief] = useState('')
  const [door, setDoor] = useState<Door | null>(null)
  const action = useAction()
  const q = `region=${encodeURIComponent(region)}&role=${encodeURIComponent(role)}`
  const key = missions.map((m) => m.id + m.status).join()

  useEffect(() => {
    fetch(`/api/suche/agents?${q}`).then((r) => (r.ok ? r.json() : [])).then(setAgents).catch(() => setAgents([]))
  }, [q, key])
  useEffect(() => {
    if (door === 'facts') fetch(`/api/suche/briefing?${q}`).then((r) => r.json()).then((b) => setBrief(b.markdown ?? '')).catch(() => {})
  }, [q, door])

  const step = isRunning(run) ? run!.steps.find((s) => s.status === 'laeuft') : undefined
  const busy = !!agents.find((a) => a.agent === 'chef')?.busy
  const working = !!action.busy || busy || !!step || missions.some((m) => m.status === 'running' || m.status === 'queued')
  const go = (name: string, path: string, body: unknown) => action.run(name, () => postJson(path, body)).then(() => setDoor(null))
  const doors: [Door, string, LucideIcon, string, string][] = [
    ['setup', 'How it started', ListChecks, 'h', 'Each step from your sentence to the search, and whether writing to people is enough.'],
    ['review', 'Review an agent', MessageSquare, 'v', 'Look at what one agent achieved and tell it what to change.'],
    ['skills', 'Skills', GraduationCap, 's', 'What each agent has learned. Add a skill or take one back.'],
    ['runs', 'More ways to run', Play, 'm', 'One more round, or a guided run through every step.'],
    ['facts', 'What they know', BookOpen, 'f', 'The facts every agent reads before it starts.'],
    ['log', 'Log and spending', Receipt, 'l', 'Every step the search took and what it cost.'],
  ]

  return (
    <>
      <Chain agents={agents} missions={missions} step={step} asked={asked.length} busy={busy} />
      <ActionError error={action.error} />
      <div className="moments">
        {pattern && <FalsePattern driver={pattern} />}
        <NewSkill agents={agents} />
      </div>
      {!working && asked.slice(-1).map((d) => <Frage key={d.id} decision={d} />)}
      <nav className="doors" aria-label="More about the agents">
        {doors.filter(([id]) => id !== 'setup' || run).map(([id, label, Icon, k, tip]) => (
          <button key={id} className="hx-btn hx-btn--ghost" onClick={() => setDoor(id)} data-key={k} title={tip}><Icon size={16} />{label}</button>
        ))}
      </nav>
      {door && (
        <Dialog title={doors.find(([id]) => id === door)![1]} close={() => setDoor(null)}>
          {door === 'setup' && run && <div className="door-one"><SucheAufbau run={run} /></div>}
          {(door === 'review' || door === 'skills') && <SucheSkills agents={agents} region={region} part={door} />}
          {door === 'log' && <div className="hx-stack">{log}</div>}
          {door === 'facts' && <div className="hx-stack">{brief.split('\n').filter((l) => l.trim()).map((l, i) => l.startsWith('#') ? <b key={i}>{l.replace(/^#+\s*/, '')}</b> : <span key={i} className="hx-ink-2">{l}</span>)}</div>}
          {door === 'runs' && (
            <ul className="runs">
              <li><button className="hx-btn" disabled={working} onClick={() => go('round', '/api/suche/hirn/runde', { region, role })}><Repeat size={16} />One more round</button><span>The Search Lead plans again with what it has learned.</span></li>
              <li><button className="hx-btn" disabled={!need || search.busy} onClick={() => { search.start(); setDoor(null) }}><Users size={16} />Only look for people</button><span>Skips the planning.</span></li>
              <li><button className="hx-btn" disabled={working} onClick={() => go('demo', '/api/suche/demo/start', { fresh: !!run })}><Play size={16} />Guided run</button><span>The whole search, about a minute.{run && ' Deletes what was entered since the start.'}</span></li>
              <li><button className="hx-btn" disabled={working} onClick={() => go('pipeline', '/api/suche/demo/pipeline', { fresh: !!run })}><Play size={16} />Full run</button><span>From the search to the first weeks at work, under four minutes.{run && ' Deletes what was entered since the start.'}</span></li>
            </ul>
          )}
        </Dialog>
      )}
    </>
  )
}
