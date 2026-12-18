import { useEffect, useRef, useState } from 'react'
import { Hash, MapPin, MessageSquarePlus, Send, Sparkles } from 'lucide-react'
import { clock, useLive, type Overview } from './data'

type Channel = { id: string; at: number; name: string; region: string; topic: string; created_by: string; count: number; last: Message | null }
type Message = { id: string; at: number; channel_id: string; text: string; author: string; who: 'human' | 'agent'; role: string; agent: string }

// Who can be @mentioned, and in what colour they speak.
const CREW: [string, string, string][] = [
  ['chief', 'Chief', 'Chief Agent'], ['lead', 'Lead', 'Search Lead'], ['scout', 'Scout', 'Scout'], ['sourcer', 'Sourcer', 'Sourcer'],
  ['checker', 'Checker', 'Checker'], ['channels', 'Channels', 'Channel planner'], ['forecast', 'Forecast', 'Forecast'], ['interviewer', 'Interviewer', 'Interviewer'],
]
const TONE: Record<string, string> = { chief: 'neon', chef: 'violet', scout: 'info', sourcer: 'violet', pruefer: 'teal', kanal: 'warning', auswertung: 'info', gespraech: 'teal' }

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api/management/${path}`, { method, headers: { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status}`)
  return r.json()
}

/** Team chat: management and operators talk to the local agents, one channel per region, plus topics anyone opens. */
export default function TeamChat() {
  const list = useLive<Channel[]>('channels') ?? []
  const o = useLive<Overview>('overview')
  const [open, setOpen] = useState<string>(() => localStorage.getItem('ht-channel') ?? '')
  const current = list.find((c) => c.id === open) ?? list[0]
  const msgs = useLive<Message[]>(current ? `messages?channel=${current.id}` : 'messages?channel=-') ?? []
  const [me, setMe] = useState(() => localStorage.getItem('ht-name') ?? '')
  const [role, setRole] = useState<'management' | 'operator'>(() => (localStorage.getItem('ht-role') as 'management' | 'operator') ?? 'operator')
  const [text, setText] = useState('')
  const [waiting, setWaiting] = useState(0)
  const [error, setError] = useState('')
  const [adding, setAdding] = useState(false)
  const [region, setRegion] = useState('')
  const [topic, setTopic] = useState('')
  const end = useRef<HTMLDivElement>(null)

  useEffect(() => { if (current) localStorage.setItem('ht-channel', current.id) }, [current])
  useEffect(() => { end.current?.scrollIntoView({ block: 'end' }) }, [msgs.length, current?.id])
  // Show "typing" until an agent answers after our last message.
  const lastHuman = msgs.findLastIndex((m) => m.who === 'human')
  const typing = waiting > 0 && lastHuman >= 0 && !msgs.slice(lastHuman + 1).some((m) => m.who === 'agent')
  useEffect(() => { if (!typing) return; const t = setTimeout(() => setWaiting(0), 30000); return () => clearTimeout(t) }, [typing])

  const send = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!current || !text.trim()) return
    const name = me.trim() || (role === 'management' ? 'Management' : 'Operator')
    localStorage.setItem('ht-name', me.trim())
    localStorage.setItem('ht-role', role)
    setError('')
    try {
      await call('POST', 'messages', { channel_id: current.id, text: text.trim(), author: name, role, who: 'human' })
    } catch (err) {
      return setError(`Not sent: ${err instanceof Error ? err.message : err}`)
    }
    setText('')
    setWaiting(Date.now())
  }
  const start = async (e: React.FormEvent) => {
    e.preventDefault()
    setError('')
    const c = await call<Channel>('POST', 'channels', { region, topic, created_by: me || role }).catch((err) => { setError(`Not opened: ${err instanceof Error ? err.message : err}`); return null })
    if (!c) return
    setOpen(c.id)
    setAdding(false)
    setRegion('')
    setTopic('')
  }

  const general = list.filter((c) => !c.region && !c.topic)
  const regions = list.filter((c) => c.region && !c.topic)
  const topics = list.filter((c) => c.topic)
  const Item = ({ c }: { c: Channel }) => (
    <button className="hx-btn hx-btn--ghost tc-chan" data-row aria-current={c.id === current?.id || undefined} onClick={() => setOpen(c.id)}>
      {c.region && !c.topic ? <MapPin size={14} /> : <Hash size={14} />}
      <span className="tc-chan__name">{c.topic || c.region || c.name}</span>
      {c.count > 0 && <span className="tc-chan__n">{c.count}</span>}
    </button>
  )

  return (
    <div className="tc">
      <aside className="tc-side">
        <p className="tc-side__h">Team</p>
        {general.map((c) => <Item key={c.id} c={c} />)}
        <p className="tc-side__h">Regions</p>
        {regions.map((c) => <Item key={c.id} c={c} />)}
        {topics.length > 0 && <p className="tc-side__h">Conversations</p>}
        {topics.map((c) => <Item key={c.id} c={c} />)}
        {adding ? (
          <form className="tc-new" onSubmit={start}>
            <select className="hx-select hx-select--sm" value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region">
              <option value="">All regions</option>
              {o?.regions.map((r) => <option key={r.region} value={r.region}>{r.region}</option>)}
            </select>
            <input className="hx-input hx-input--sm" required placeholder="Topic, e.g. Spring ad budget" value={topic} onChange={(e) => setTopic(e.target.value)} />
            <div className="hx-row"><button type="button" className="hx-btn hx-btn--sm hx-btn--ghost" onClick={() => setAdding(false)}>Cancel</button><button className="hx-btn hx-btn--sm hx-btn--primary">Open</button></div>
          </form>
        ) : (
          <button className="hx-btn hx-btn--sm hx-btn--ghost tc-add" data-key="n" onClick={() => setAdding(true)}><MessageSquarePlus size={14} />New conversation</button>
        )}
      </aside>

      <section className="tc-main">
        {current && (
          <header className="tc-head">
            <h2><span className="neon">{current.topic || current.region || 'General'}</span></h2>
            <span className="hx-ink-2">{current.region ? 'Search Lead answers, @mention anyone' : 'Chief Agent answers, @mention anyone'}</span>
          </header>
        )}
        <div className="tc-log">
          {msgs.length === 0 && <p className="hx-ink-2 tc-empty">No messages yet. Say what you need; the agents answer here, and instructions become directives.</p>}
          {msgs.map((m) => (
            <div key={m.id} className="tc-msg" data-who={m.who}>
              <span className="tc-av" data-tone={TONE[m.agent] ?? ''}>{m.who === 'agent' ? <Sparkles size={14} /> : m.author.slice(0, 2)}</span>
              <div>
                <p className="tc-meta"><b className={m.agent === 'chief' ? 'neon' : ''}>{m.author}</b><span>{m.who === 'agent' ? 'agent' : m.role}</span><time>{clock(m.at)}</time></p>
                <p className="tc-text">{m.text.split(/(@[A-Za-zäöü]+)/g).map((part, i) => part.startsWith('@') ? <mark key={i}>{part}</mark> : part)}</p>
              </div>
            </div>
          ))}
          {typing && <p className="tc-typing"><i /><i /><i /> {current?.region ? 'The local agents are' : 'The Chief Agent is'} typing</p>}
          <div ref={end} />
        </div>
        <div className="tc-mentions">
          {CREW.map(([tag, short, full]) => <button key={tag} type="button" className="hx-chip" title={full} onClick={() => setText((t) => `${t}${t && !t.endsWith(' ') ? ' ' : ''}@${tag} `)}>@{short}</button>)}
        </div>
        {error && <p className="hx-badge" data-tone="critical">{error}</p>}
        <form className="tc-bar" onSubmit={send}>
          <input className="hx-input tc-me" placeholder="Your name" value={me} onChange={(e) => setMe(e.target.value)} aria-label="Your name" />
          <select className="hx-select tc-role" value={role} onChange={(e) => setRole(e.target.value as 'management' | 'operator')} aria-label="You post as">
            <option value="operator">Operator</option><option value="management">Management</option>
          </select>
          <input data-key="e" className="hx-input" placeholder={current?.region ? `Message the ${current.region} team …` : 'Message the team …'} value={text} onChange={(e) => setText(e.target.value)} aria-label="Message" />
          <button className="hx-btn hx-btn--primary" disabled={!text.trim()}><Send size={16} />Send</button>
        </form>
      </section>
    </div>
  )
}
