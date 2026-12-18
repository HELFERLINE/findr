import { useEffect, useMemo, useRef, useState } from 'react'
import { DoorOpen, Send, Sparkles, X } from 'lucide-react'
import { euro as eur, stream, update, useItems, type Activity, type Decision } from '../api'
import { Badge, Parts } from '../ui'
import { costsThisWeek, focusRegion, isQuestion, needFromYou, reportsFor, speak, weekStart, whereBehind, type Report, type ReportKind } from './boardReports'
import { useHealth, useLive, type Overview } from './management/data'
import './management/management.css'
import './buero.css'

type Mission = { id: string; agent: string; goal: string; status: string; result: string; at: number; cost_eur: number }
export type Agent = {
  key: string; name: string; title: string; team: string; dm: boolean; charter: string
  current: Mission | null; results: { text: string; status: string; at: number; cost_eur: number }[]
  last: { text: string; at: number } | null; cost_today: number; actions_today: number
  waiting: { id: string; question: string; kind: string; options: string[] }[]
}
export type State = { region: string; regions: string[]; now: number; agents: Agent[]; handover: { agent: string; goal: string; at: number; id: string } | null; recent: Activity[] }

// Grundriss in Prozent der Bürofläche. Sitzplatz = vor dem Tisch.
const DESKS: Record<string, [number, number]> = {
  scout: [11, 26], sourcer: [27, 26], pruefer: [43, 26], kanal: [59, 26],
  chef: [11, 76], auswertung: [29, 76], gespraech: [63, 76], management: [83, 76],
}
export const TONE: Record<string, string> = {
  management: 'warning', chef: 'accent', scout: 'teal', sourcer: 'violet', pruefer: 'ok', kanal: 'serious', auswertung: 'info', gespraech: 'pink',
}

/** Leadership on the Board. Work agents stay in the regional offices. */
export const MANAGER_KEYS = new Set(['management', 'chef', 'auswertung'])
export const isManager = (key: string) => MANAGER_KEYS.has(key)
const roleTitle = (a: { key: string; title: string }) => (a.key === 'chef' ? 'Search Lead' : a.title)
const displayName = (a: { key: string; name: string }) => (a.key === 'chef' ? 'Search Lead' : a.name)

/** What you can raise with each agent, and how you reach them. The floor plan on the map stays; the Board tab shows managers only. */
const ABOUT: Record<string, { reach: string; topics: string[] }> = {
  management: { reach: 'Agent 1on1', topics: ['Whole team', 'Directives', 'Briefing'] },
  chef: { reach: 'Via the Chief', topics: ['Next missions', 'Budget', 'Bottlenecks'] },
  scout: { reach: 'Message directly', topics: ['Job market', 'Catchment', 'Competitors'] },
  sourcer: { reach: 'Message directly', topics: ['Who fits', 'Where to look', 'Draft messages'] },
  pruefer: { reach: 'Message directly', topics: ['Fit check', 'Red flags', 'Who to invite'] },
  kanal: { reach: 'Message directly', topics: ['Channels', 'Ad cost', 'Competitor ads'] },
  auswertung: { reach: 'Via the Chief', topics: ['Forecast', 'Open seats', 'What it costs'] },
  gespraech: { reach: 'Via the Chief', topics: ['Interviews', 'Scores', 'Hire or reject'] },
}
const about = (a: Agent) => ABOUT[a.key] ?? { reach: a.dm ? 'Message directly' : 'Via the Chief', topics: [a.title] }
const DOOR: [number, number] = [70, 30]
const TABLE: [number, number] = [46, 54]

const short = (s: string, n = 70) => (s.length > n ? `${s.slice(0, n - 1)}…` : s)
const ago = (sec: number) => (sec < 60 ? 'just now' : sec < 3600 ? `${Math.round(sec / 60)} min ago` : `${Math.round(sec / 3600)} h ago`)

type Look = { pos: [number, number]; mode: 'idle' | 'working' | 'waiting' | 'handover' | 'reporting'; bubble: string }
const MODE: Record<Look['mode'], [string, string]> = {
  idle: ['', 'Ready'], working: ['violet', 'Working'], waiting: ['warning', 'Needs you'], handover: ['info', 'Handing over'], reporting: ['ok', 'Reporting'],
}

function look(a: Agent, s: State, now: number, doorIndex: number, tableIndex: number): Look {
  const [x, y] = DESKS[a.key] ?? [50, 50]
  const home: [number, number] = [x, y + 9]
  if (a.waiting.length) return { pos: [DOOR[0] - 1 - (doorIndex % 2) * 9, DOOR[1] + 8 + doorIndex * 11], mode: 'waiting', bubble: `Waiting for you: ${a.waiting[0].question}` }
  if (a.key === 'chef' && s.handover && now - s.handover.at < 8) {
    const [tx, ty] = DESKS[s.handover.agent] ?? TABLE
    return { pos: [tx + 6, ty + 10], mode: 'handover', bubble: `Over to you: ${s.handover.goal}` }
  }
  if (a.current) return { pos: home, mode: 'working', bubble: a.current.goal }
  const since = a.last ? now - a.last.at : 1e9
  if (a.last && since < 14 && /^(done|fertig)|\bfertig\b|^.{0,12} fertig:/i.test(a.last.text))
    return { pos: [TABLE[0] - 6 + tableIndex * 8, TABLE[1] + 9], mode: 'reporting', bubble: `Result: ${a.last.text}` }
  if (a.last && since < 30) return { pos: home, mode: 'working', bubble: a.last.text }
  return { pos: home, mode: 'idle', bubble: a.last ? a.last.text : 'Ready' }
}

export function useOffice(region: string) {
  const [s, setS] = useState<State | null>(null)
  const skew = useRef(0)
  useEffect(() => {
    let stop = false
    const load = () =>
      fetch(`/api/suche/buero/state?region=${encodeURIComponent(region)}`).then((r) => r.json()).then((d: State) => {
        if (stop) return
        skew.current = d.now - Date.now() / 1000
        setS(d)
      }).catch(() => {})
    load()
    let t: ReturnType<typeof setTimeout> | undefined
    const changed = (e: MessageEvent) => {
      if (['missions', 'activities', 'decisions', 'messages', 'ready'].includes(e.data)) {
        clearTimeout(t)
        t = setTimeout(load, 150)
      }
    }
    stream.addEventListener('message', changed)
    const every = setInterval(load, 15000)
    return () => { stop = true; stream.removeEventListener('message', changed); clearInterval(every); clearTimeout(t) }
  }, [region])
  return { s, skew }
}

function Figure({ a, l, selected, onClick }: { a: Agent; l: Look; selected: boolean; onClick: () => void }) {
  const [walking, setWalking] = useState(false)
  const prev = useRef(l.pos.join())
  useEffect(() => {
    if (prev.current === l.pos.join()) return
    prev.current = l.pos.join()
    setWalking(true)
    const t = setTimeout(() => setWalking(false), 1600)
    return () => clearTimeout(t)
  }, [l.pos])
  return (
    <button
      className="bo-fig" data-tone={TONE[a.key]} data-mode={walking ? 'walking' : l.mode} aria-pressed={selected}
      style={{ left: `${l.pos[0]}%`, top: `${l.pos[1]}%` }} onClick={onClick} title={`${a.name}: ${a.title}`}
    >
      <span className="bo-bubble" data-mode={l.mode}>{short(l.bubble, l.mode === 'idle' ? 40 : 80)}</span>
      <span className="bo-body"><i className="bo-head" /><i className="bo-torso" /><i className="bo-leg" /><i className="bo-leg bo-leg--r" /></span>
      <span className="bo-name">{a.name}</span>
    </button>
  )
}

export function Office({ s, now, selected, select, missionsToday, found }: { s: State; now: number; selected: string; select: (k: string) => void; missionsToday: number; found: number }) {
  let door = 0, table = 0
  const looks = s.agents.map((a) => {
    const l = look(a, s, now, door, table)
    if (l.mode === 'waiting') door++
    if (l.mode === 'reporting') table++
    return l
  })
  const board = s.agents.filter((a) => a.current).map((a) => `${a.name}: ${a.current!.goal}`)
  return (
    <div className="bo-floor" role="img" aria-label="Top view of the HR office">
      <div className="bo-room bo-room--you"><span className="bo-label">Your office</span><i className="bo-desk bo-desk--big" style={{ left: '50%', top: '42%' }} /><i className="bo-you" /><i className="bo-plant" style={{ right: '8%', top: '12%' }} /></div>
      <div className="bo-door" style={{ left: `${DOOR[0] + 3.4}%`, top: `${DOOR[1] - 8}%` }}><DoorOpen size={14} /></div>
      <div className="bo-whiteboard">
        <b>{s.region} today</b>
        <span>{missionsToday} {missionsToday === 1 ? "mission" : "missions"}, {found} people found</span>
        {(board.length ? board : ['Nobody on a mission right now']).slice(0, 3).map((t) => <span key={t} className="bo-wb-line">{short(t, 46)}</span>)}
      </div>
      <div className="bo-table" style={{ left: `${TABLE[0]}%`, top: `${TABLE[1]}%` }}><span>Meeting table</span></div>
      <i className="bo-plant" style={{ left: '2%', top: '50%' }} />
      <i className="bo-plant" style={{ left: '94%', top: '52%' }} />
      <i className="bo-coffee" style={{ left: '48%', top: '86%' }} />
      <i className="bo-rug" />
      {s.agents.map((a) => {
        const [x, y] = DESKS[a.key] ?? [50, 50]
        const l = looks[s.agents.indexOf(a)]
        const busy = l.mode === 'working' && l.pos[1] === y + 9
        return (
          <div key={a.key} className="bo-desk" data-busy={busy} style={{ left: `${x}%`, top: `${y}%` }}>
            <i className="bo-screen" /><i className="bo-keys" />
            <span className="bo-plate">{a.name}</span>
          </div>
        )
      })}
      {s.agents.map((a, i) => <Figure key={a.key} a={a} l={looks[i]} selected={selected === a.key} onClick={() => select(a.key)} />)}
    </div>
  )
}

export function Dm({ agent, region }: { agent: Agent; region: string }) {
  const all = useItems('messages')
  const msgs = all.filter((m) => m.agent === agent.key)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const end = useRef<HTMLDivElement>(null)
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [msgs.length, busy])
  const send = async () => {
    if (!text.trim() || busy) return
    setBusy(true)
    const body = { agent: agent.key, text: text.trim(), region }
    setText('')
    const r = await fetch('/api/suche/buero/dm', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }).catch(() => null)
    if (!r?.ok) { setText(body.text); alert(`${agent.name} did not get that (${r ? r.status : 'server not reachable'}). Try again.`) }
    setBusy(false)
  }
  const hint = { scout: 'Check the job market in Tampines too', sourcer: 'Search more in Bugis, prefer students', pruefer: 'Be strict about the bike requirement', kanal: 'Price an Instagram ad for students' }[agent.key] ?? ''
  return (
    <div className="bo-dm">
      <div className="bo-dm__log">
        {msgs.length === 0 && <p className="hx-ink-2">Send {agent.name} an instruction. It becomes a directive for all agents and a mission for {agent.name}.</p>}
        {msgs.map((m) => (
          <div key={m.id} className="bo-msg" data-who={m.author}>
            <span className="bo-msg__who">{m.author === 'human' ? 'You' : agent.name}{m.kind === 'result' && <Badge tone="ok">Result</Badge>}</span>
            <span className="bo-msg__text">{m.text}</span>
          </div>
        ))}
        {busy && <div className="bo-msg" data-who="agent"><span className="bo-msg__who">{agent.name}</span><span className="bo-msg__text bo-typing"><i /><i /><i /></span></div>}
        <div ref={end} />
      </div>
      <form className="bo-dm__send" onSubmit={(e) => { e.preventDefault(); send() }}>
        <input className="hx-input" value={text} placeholder={hint} onChange={(e) => setText(e.target.value)} />
        <button className="hx-btn hx-btn--primary" disabled={busy || !text.trim()}><Send size={16} />Send</button>
      </form>
    </div>
  )
}

function Waiting({ items, decisions }: { items: Agent['waiting']; decisions: Decision[] }) {
  return (
    <>
      {items.map((w, wi) => {
        const d = decisions.find((x) => x.id === w.id)
        return (
          <div key={w.id} className="bo-ask">
            <b>{w.question}</b>
            {d?.reason && <span className="hx-ink-2">{d.reason}</span>}
            <div className="bo-ask__opts">
              {(d?.options ?? []).map((o, i) => (
                <button key={o.label} className={wi === 0 && i === 0 ? 'hx-btn hx-btn--primary' : 'hx-btn hx-btn--ghost'} onClick={() => update('decisions', w.id, { chosen: i })}><Parts of={[o.label, o.cost_eur > 0 && eur(o.cost_eur)]} /></button>
              ))}
            </div>
          </div>
        )
      })}
    </>
  )
}

const QUICK: { id: ReportKind; label: string; ask: string }[] = [
  { id: 'costs', label: 'Costs this week', ask: 'What did we spend this week, by region, agent and channel?' },
  { id: 'behind', label: 'Where are we behind?', ask: 'Where are we behind?' },
  { id: 'need', label: 'What do you need from me?', ask: 'What do you need from me? Which decisions are open?' },
]

type Bubble = { id: string; kind: 'you' | 'agent'; text: string } | { id: string; kind: 'card'; report: Report }

function ReportCard({ report }: { report: Report }) {
  return (
    <div className="bo-card">
      <b>{report.title}</b>
      {report.lines.length > 0 && (
        <ul>
          {report.lines.map((line, i) => (
            <li key={`${line.group ?? ''}${line.label}${i}`}>
              {line.group && (i === 0 || report.lines[i - 1].group !== line.group) && <span className="bo-card__group">{line.group}</span>}
              {line.href ? <a href={line.href}>{line.label}</a> : <span>{line.label}</span>}
              <span className="hx-num">{line.value}</span>
            </li>
          ))}
        </ul>
      )}
      {report.note && <p className="hx-ink-2">{report.note}</p>}
    </div>
  )
}

/** Ask one manager. The Chief answers in chat; the Lead takes an instruction as a mission; reports are cards from the live numbers. */
function ManagerTalk({ agent, region }: { agent: Agent; region: string }) {
  const overview = useLive<Overview>('overview')
  const health = useHealth()
  const activities = useItems('activities')
  const missions = useItems('missions')
  const channels = useItems('channels')
  const decisions = useItems('decisions')
  const [threads, setThreads] = useState<Record<string, Bubble[]>>({})
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState('')
  const end = useRef<HTMLDivElement>(null)
  const thread = threads[agent.key] ?? []
  // The Chief keeps its conversation on the server (/api/chief/history), so the Board picks it up again after a reload.
  useEffect(() => {
    if (agent.key !== 'management') return
    fetch('/api/chief/history?audience=board').then((r) => r.ok ? r.json() : null).then((h: { messages: { id: string; role: string; text: string }[] } | null) => {
      if (h?.messages.length) setThreads((t) => t.management?.length ? t : { ...t, management: h.messages.map((m) => ({ id: m.id, kind: m.role === 'user' ? 'you' as const : 'agent' as const, text: m.text })) })
    }).catch(() => {})
  }, [agent.key])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [thread.length, busy, agent.key])

  const push = (key: string, bubble: Bubble) => setThreads((t) => ({ ...t, [key]: [...(t[key] ?? []), bubble] }))
  const cardFor = (kind: ReportKind, about: string): Report => {
    const since = weekStart()
    const named = focusRegion(about, overview?.regions ?? [])
    if (kind === 'costs') return costsThisWeek({ activities, missions, channels, since, region: named ?? region })
    if (kind === 'behind') return whereBehind(overview, health, named)
    return needFromYou(decisions, health)
  }

  const run = async (text: string, preset?: ReportKind[]) => {
    const trimmed = text.trim()
    if (!trimmed || busy) return
    const key = agent.key
    setBusy(true)
    setFailed('')
    setDraft('')
    const id = () => crypto.randomUUID()
    push(key, { id: id(), kind: 'you', text: trimmed })
    const found = reportsFor(trimmed)
    const mission = key === 'chef' && preset === undefined && !isQuestion(trimmed) && found.length === 0
    const cards: ReportKind[] = preset ?? (found.length ? found : key !== 'management' && !mission ? ['behind', 'need'] : [])
    for (const kind of cards) push(key, { id: id(), kind: 'card', report: cardFor(kind, trimmed) })
    try {
      if (key === 'management') {
        const history = (threads[key] ?? []).flatMap((b) => b.kind === 'card' ? [] : [{ role: b.kind === 'you' ? 'user' as const : 'assistant' as const, content: b.text }])
        const messages = [...history, { role: 'user' as const, content: trimmed }]
        const r = await fetch('/api/management/chat', {
          method: 'POST', headers: { 'content-type': 'application/json' }, signal: AbortSignal.timeout(40000),
          body: JSON.stringify({ audience: 'board', messages }),
        })
        if (!r.ok) throw new Error(`The Chief did not answer (${r.status}).`)
        const data = await r.json() as { reply?: string; done?: string[] }
        const logged = (data.done ?? []).map((d) => `Logged: ${d}`).join(' ')
        push(key, { id: id(), kind: 'agent', text: [data.reply || 'I have nothing to add from the numbers.', logged].filter(Boolean).join(' ') })
      } else if (mission) {
        const r = await fetch('/api/suche/hirn/mission', {
          method: 'POST', headers: { 'content-type': 'application/json' }, signal: AbortSignal.timeout(20000),
          body: JSON.stringify({ agent: 'chef', region, goal: trimmed.slice(0, 120), instructions: trimmed, source: 'mensch' }),
        })
        if (!r.ok) throw new Error(`The Search Lead could not take that (${r.status}).`)
        const missionBody = await r.json() as { goal?: string }
        push(key, { id: id(), kind: 'agent', text: `Taken. I will run that as the next round in ${region}: ${missionBody.goal || trimmed.slice(0, 120)}` })
      } else {
        const spoken = cards.map((kind) => speak(cardFor(kind, trimmed))).join(' ')
        const extra = key === 'auswertung' && !preset && found.length === 0 ? ' I report the numbers. I do not move budget myself.' : ''
        push(key, { id: id(), kind: 'agent', text: `${spoken}${extra}`.trim() || 'Nothing to add from the numbers.' })
      }
    } catch (e) {
      const message = e instanceof Error && e.name === 'TimeoutError' ? 'That took too long. The report above is from the live numbers.' : e instanceof Error ? e.message : 'The server did not answer.'
      setFailed(message)
      push(key, { id: id(), kind: 'agent', text: message })
    } finally {
      setBusy(false)
    }
  }

  const hint = agent.key === 'chef' ? 'Put the next round on the open gap' : agent.key === 'auswertung' ? 'Where does the budget fall short?' : 'Should we shift budget to Singapore?'
  return (
    <div className="bo-talk">
      <h3 className="bo-h3">Ask {displayName(agent)}</h3>
      <div className="bo-quick">
        {QUICK.map((q) => (
          <button key={q.id} type="button" className="hx-btn hx-btn--sm" disabled={busy} onClick={() => run(agent.key === 'management' ? q.ask : q.label, [q.id])}>{q.label}</button>
        ))}
      </div>
      <div className="bo-thread" aria-live="polite">
        {thread.length === 0 && <p className="hx-ink-2">Ask for a decision or a report. Answers show up here as a message or a card.</p>}
        {thread.map((b) => b.kind === 'card'
          ? <ReportCard key={b.id} report={b.report} />
          : (
            <div key={b.id} className="bo-msg" data-who={b.kind === 'you' ? 'human' : 'agent'}>
              <span className="bo-msg__who">{b.kind === 'you' ? 'You' : displayName(agent)}</span>
              <span className="bo-msg__text">{b.text}</span>
            </div>
          ))}
        {busy && <div className="bo-msg" data-who="agent"><span className="bo-msg__who">{displayName(agent)}</span><span className="bo-msg__text bo-typing"><i /><i /><i /></span></div>}
        <div ref={end} />
      </div>
      {failed && !busy && <p className="bo-talk__error" role="alert">{failed}</p>}
      <form className="bo-dm__send" onSubmit={(e) => { e.preventDefault(); run(draft) }}>
        <input className="hx-input" data-key="e" value={draft} placeholder={hint} aria-label={`Ask ${displayName(agent)}`} onChange={(e) => setDraft(e.target.value)} />
        <button className="hx-btn hx-btn--primary" disabled={busy || !draft.trim()}>{busy ? <span className="hx-spinner" /> : <Send size={16} />}Send</button>
      </form>
    </div>
  )
}

export function Side({ a, s, now, decisions, close }: { a: Agent; s: State; now: number; decisions: Decision[]; close: () => void }) {
  return (
    <aside className="hx-panel bo-side">
      <header className="hx-panel__header">
        <span className="bo-dot" data-tone={TONE[a.key]} />
        <h2 className="hx-panel__title">{displayName(a)}</h2>
        <span className="hx-spacer" />
        <button className="hx-btn hx-btn--ghost" data-key="esc" onClick={close} aria-label="Close"><X size={16} /></button>
      </header>
      <div className="hx-panel__body hx-stack bo-side__body">
        <p className="bo-reach">{about(a).reach}</p>
        <div className="bo-topics" aria-label="Talk about">{about(a).topics.map((t) => <span key={t} className="bo-topic">{t}</span>)}</div>
        {a.charter.length < 280
          ? <p className="bo-role">{a.charter}</p>
          : <details className="bo-charter"><summary>Role</summary><p>{a.charter}</p></details>}
        <dl className="hx-kv">
          <dt>Now</dt><dd>{a.current ? a.current.goal : a.waiting.length ? 'Waiting at your door' : a.last && now - a.last.at < 30 ? short(a.last.text, 90) : 'At the desk, ready'}</dd>
          <dt>Cost today</dt><dd>{eur(a.cost_today)}, {a.actions_today} actions</dd>
          {a.last && <><dt>Last seen</dt><dd>{ago(now - a.last.at)}</dd></>}
        </dl>
        {a.waiting.length > 0 && <Waiting items={a.waiting} decisions={decisions} />}
        {a.results.length > 0 && (
          <div>
            <h3 className="bo-h3">Latest results</h3>
            <ul className="bo-results">
              {a.results.map((r) => <li key={`${r.at}${r.text}`}><span>{short(r.text, 140)}</span><span className="hx-ink-2"><Parts of={[ago(now - r.at), r.cost_eur > 0 && eur(r.cost_eur)]} /></span></li>)}
            </ul>
          </div>
        )}
        {isManager(a.key) && <ManagerTalk agent={a} region={s.region} />}
        {a.dm && <><h3 className="bo-h3">Direct message</h3><Dm agent={a} region={s.region} /></>}
        {!a.dm && !isManager(a.key) && <p className="hx-ink-2">To steer {a.name}, talk to the Chief on the Team. {a.name} covers {about(a).topics.join(', ').toLowerCase()}.</p>}
      </div>
    </aside>
  )
}

function lineFor(a: Agent, s: State, now: number) {
  const l = look(a, s, now, 0, 0)
  const text = l.mode === 'idle' ? (a.last ? short(a.last.text, 90) : 'At the desk, ready') : a.waiting.length ? a.waiting[0].question : short(l.bubble, 110)
  return { mode: l.mode, text }
}

function Station({ a, s, now, selected, onSelect }: { a: Agent; s: State; now: number; selected: boolean; onSelect: () => void }) {
  const { mode, text } = lineFor(a, s, now)
  const [tone, label] = MODE[mode]
  const info = about(a)
  return (
    <button type="button" className="bo-station" data-row data-mode={mode} aria-pressed={selected} onClick={onSelect}>
      <span className="bo-station__top">
        <span className="bo-station__name">{displayName(a)}</span>
        <Badge tone={tone}>{label}</Badge>
      </span>
      {!roleTitle(a).startsWith(displayName(a)) && <span className="bo-station__title">{roleTitle(a)}</span>}
      <span className="bo-topics">{info.topics.map((t) => <span key={t} className="bo-topic">{t}</span>)}</span>
      <span className="bo-station__now">{text}</span>
      <span className="bo-station__foot"><span>{info.reach}</span><span>{eur(a.cost_today)} today</span></span>
    </button>
  )
}

function Stations({ s, now, selected, select }: { s: State; now: number; selected: string; select: (k: string) => void }) {
  const managers = s.agents.filter((a) => isManager(a.key))
  return (
    <div className="bo-rooms">
      <section aria-label="Managers">
        <div className="bo-stations">{managers.map((a) => <Station key={a.key} a={a} s={s} now={now} selected={selected === a.key} onSelect={() => select(a.key === selected ? '' : a.key)} />)}</div>
      </section>
    </div>
  )
}

function Guide({ s, now, decisions, select }: { s: State; now: number; decisions: Decision[]; select: (k: string) => void }) {
  const managers = s.agents.filter((a) => isManager(a.key))
  const waiting = managers.filter((a) => a.waiting.length)
  return (
    <aside className="hx-panel bo-side">
      <header className="hx-panel__header"><h2 className="hx-panel__title">{waiting.length > 0 ? 'Waiting for you' : 'Talk to a manager'}</h2></header>
      <div className="hx-panel__body hx-stack bo-side__body">
        {waiting.length > 0 && (
          <div className="hx-stack">
            {waiting.map((a) => <div key={a.key}><span className="bo-who"><span className="bo-dot" data-tone={TONE[a.key]} />{displayName(a)}</span><Waiting items={a.waiting} decisions={decisions} /></div>)}
          </div>
        )}
        <ul className="bo-people">
          {managers.map((a) => {
            const [, label] = MODE[lineFor(a, s, now).mode]
            return (
              <li key={a.key}>
                <button type="button" onClick={() => select(a.key)}>
                  <span className="bo-dot" data-tone={TONE[a.key]} />
                  <span className="bo-people__main"><b>{displayName(a)}</b><span className="hx-ink-2">{about(a).topics.join(', ')}</span></span>
                  <span className="hx-ink-2 bo-people__when">{label}</span>
                </button>
              </li>
            )
          })}
        </ul>
        <p className="ai"><Sparkles size={16} /><span>Pick a manager to talk to.</span></p>
      </div>
    </aside>
  )
}

export default function Buero() {
  const [region, setRegion] = useState('')
  const { s, skew } = useOffice(region)
  const [selected, setSelected] = useState('')
  const [clock, setClock] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setClock(Date.now()), 1000); return () => clearInterval(t) }, [])
  const decisions = useItems('decisions')
  const missions = useItems('missions')
  const activities = useItems('activities')
  const now = clock / 1000 + skew.current
  const day = useMemo(() => { const d = new Date(); d.setHours(0, 0, 0, 0); return d.getTime() / 1000 }, [])
  const sinceMonday = useMemo(() => weekStart(), [])
  if (!s) return <main className="page bo-page mc"><span className="hx-spinner" /></main>
  const managers = s.agents.filter((a) => isManager(a.key))
  const reg = s.region.toLowerCase()
  const missionsToday = missions.filter((m) => m.region.toLowerCase() === reg && m.at >= day).length
  const spentWeek = activities.filter((a) => a.at >= sinceMonday).reduce((n, a) => n + (a.cost_eur || 0), 0)
  const working = managers.filter((a) => lineFor(a, s, now).mode === 'working' || lineFor(a, s, now).mode === 'handover').length
  const open = decisions.filter((d) => d.chosen === null).length
  const agent = managers.find((a) => a.key === selected)
  return (
    <main className="page bo-page mc cast">
      <header className="page__head bo-top">
        <div className="bo-top__title">
          <h1 className="neon">Team</h1>
          <p className="bo-sub">Ask the managers about costs, progress and open decisions.</p>
        </div>
        <span className="hx-spacer" />
        <div className="bo-top__tools">
          {s.regions.length > 1 ? (
            <select className="hx-select bo-region" value={s.region} onChange={(e) => setRegion(e.target.value)} aria-label="Region">
              {s.regions.map((r) => <option key={r}>{r}</option>)}
            </select>
          ) : <span className="bo-live">{s.region}</span>}
        </div>
      </header>
      <section className="bo-figures" aria-label="Team right now">
        <div><span>Managers</span><b>{managers.length}</b><small>Chief, Search Lead, Forecast</small></div>
        <div><span>Working</span><b>{working}</b><small>{missionsToday} missions today</small></div>
        <div><span>Waiting for you</span><b>{open}</b><small>{open === 1 ? 'decision' : 'decisions'}</small></div>
        <div><span>Spent this week</span><b>{eur(spentWeek)}</b><small>since Monday</small></div>
      </section>
      <div className="bo-layout">
        <Stations s={s} now={now} selected={selected} select={setSelected} />
        {agent ? <Side a={agent} s={s} now={now} decisions={decisions} close={() => setSelected('')} /> : <Guide s={s} now={now} decisions={decisions} select={setSelected} />}
      </div>
    </main>
  )
}
