import { useEffect, useLayoutEffect, useRef, useState, type RefObject } from 'react'
import { Check, Mic, Plus, Send, Sparkles, Square, Volume2, VolumeX } from 'lucide-react'
import { useChief, useHealth, useVoice } from './data'
import Orb, { type OrbState } from './Orb'
import './chief-motion.css'

/** When the Agent 1on1 overlay closes (any way), leave a frozen copy that plays the opening circle in reverse, then remove it. */
function useExitAnimation(ref: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const overlay = ref.current?.closest<HTMLElement>('.kiosk__1on1')
    const host = overlay?.parentElement
    if (!overlay || !host) return
    host.querySelectorAll('.kiosk__1on1--leaving').forEach((n) => n.remove())
    return () => {
      const still = matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement.classList.contains('reduced-animations')
      if (still || !host.isConnected) return
      const ghost = overlay.cloneNode(true) as HTMLElement
      const from = overlay.querySelectorAll('canvas'), to = ghost.querySelectorAll('canvas')
      from.forEach((c, i) => { try { to[i].getContext('2d')?.drawImage(c, 0, 0) } catch { /* empty canvas is fine */ } })
      ghost.classList.add('kiosk__1on1--leaving')
      ghost.removeAttribute('role')
      ghost.setAttribute('aria-hidden', 'true')
      ghost.inert = true
      ghost.scrollTop = overlay.scrollTop
      const done = () => ghost.remove()
      ghost.addEventListener('animationend', (e) => e.target === ghost && done())
      setTimeout(done, 1000)
      host.appendChild(ghost)
    }
  }, [ref])
}

const BOARD = ['Where do we stand?', 'What are we spending money on?', 'What do I need to decide?', 'Where are we stuck?']
const OPERATOR = ['Brief me for today', 'In Singapore, only search within 45 minutes', 'From March we need 4 technicians in Linz', 'How much has sourcing cost so far?']

/** Talk to the Chief Agent, typed or spoken. `board`: large, reads every answer aloud. Always on the dark side. */
export default function Chief({ audience, greeting }: { audience: 'operator' | 'board'; greeting?: string }) {
  const board = audience === 'board'
  const { turns, busy, ask, fresh } = useChief(audience)
  const [text, setText] = useState('')
  const [aloud, setAloud] = useState(board)
  const end = useRef<HTMLDivElement>(null)
  const root = useRef<HTMLDivElement>(null)
  useExitAnimation(root)
  const send = async (q: string) => {
    if (!q.trim() || busy) return
    setText('')
    const reply = await ask(q.trim())
    if (aloud) voice.speak(reply)
  }
  const voice = useVoice(send)
  const health = useHealth()
  useEffect(() => { end.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [turns, busy])
  const mood: OrbState = voice.listening ? 'listening' : busy ? 'thinking' : voice.speaking ? 'speaking' : 'idle'
  const status = { idle: 'Ready', listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking' }[mood]

  return (
    <div ref={root} className={`chief${board ? ' chief--board' : ''}`}>
      <div className="chief__stage">
        <Orb state={mood} size={board ? 340 : 150} stress={health?.stress} />
        <p className="chief__status" data-state={mood}><i />Chief Agent<span>{status}</span></p>
        {health && <p className="chief__health">{health.headline}</p>}
      </div>
      <div className="chief__main">
        <div className="chief__log" aria-live="polite">
          {turns.length === 0 && (
            <div className="chief__hello">
              <p><span className="neon">{board ? 'Welcome to the dark side.' : 'You have the command.'}</span> {greeting ?? (board
                ? 'I am the Chief Agent and I know what every agent is doing. Ask me anything, or tap a question below.'
                : 'Tell me what the agents should do, or ask for a status. I log directives and plans myself.')}</p>
            </div>
          )}
          {turns.map((t, i) => (
            <div key={i} className="chief__turn" data-who={t.role}>
              {t.role === 'assistant' && <span className="chief__face"><Sparkles size={board ? 22 : 16} /></span>}
              <div className="chief__bubble">
                <p>{t.content}</p>
                {t.done?.map((d) => <p key={d} className="chief__done"><Check size={14} />Logged: {d}</p>)}
              </div>
            </div>
          ))}
          {busy && <div className="chief__turn" data-who="assistant"><span className="chief__face"><Sparkles size={board ? 22 : 16} /></span><div className="chief__bubble"><span className="hx-spinner" /> Checking with the agents …</div></div>}
          {voice.listening && <div className="chief__turn" data-who="user"><div className="chief__bubble chief__bubble--live">{voice.heard || 'Listening …'}</div></div>}
          <div ref={end} />
        </div>

        <div className="chief__asks">
          {(board ? BOARD : OPERATOR).map((q) => <button key={q} className="hx-chip" disabled={busy} onClick={() => send(q)}>{q}</button>)}
          {turns.length > 0 && <button className="hx-chip" disabled={busy} onClick={() => { voice.quiet(); fresh() }} title="Start over; the old conversation stays stored"><Plus size={14} />New conversation</button>}
        </div>

        <form className="chief__bar" onSubmit={(e) => { e.preventDefault(); send(text) }}>
          {voice.canListen && (
            <button type="button" className={`hx-btn ${board ? 'hx-btn--lg ' : ''}chief__mic`} aria-pressed={voice.listening} onClick={voice.listening ? voice.stop : voice.listen} disabled={busy}>
              {voice.listening ? <><Square size={18} />Done</> : <><Mic size={18} />Speak</>}
            </button>
          )}
          <input data-key="e" className={`hx-input${board ? ' chief__input--lg' : ''}`} aria-label="Question for the Chief Agent" placeholder={board ? 'Or type a question …' : 'Directive or question …'} value={text} onChange={(e) => setText(e.target.value)} />
          <button className={`hx-btn hx-btn--primary${board ? ' hx-btn--lg' : ''}`} disabled={busy || !text.trim()}><Send size={18} />Ask</button>
          <button type="button" className={`hx-btn hx-btn--ghost${board ? ' hx-btn--lg' : ''}`} onClick={() => { if (aloud) voice.quiet(); setAloud(!aloud) }} title={aloud ? 'Stop reading answers aloud' : 'Read answers aloud'}>
            {aloud ? <><Volume2 size={18} />Voice on</> : <><VolumeX size={18} />Voice off</>}
          </button>
        </form>
      </div>
    </div>
  )
}
