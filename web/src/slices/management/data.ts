import { useCallback, useEffect, useRef, useState } from 'react'
import type { Option } from '../../api'
import { stream } from '../../api'

/** Was der Server unter /api/management/overview zusammenfasst. */
export type Region = {
  region: string; country: string; places: string[]; roles: string[]; required: number; available: number; missing: number
  candidates: number; found: number; invited: number; interviewed: number; hired: number; approved_eur: number; limit_eur: number | null
  competitors: number; plans: number; start: string; progress: number
}
export type Overview = {
  regions: Region[]
  countries: { country: string; regions: number; required: number; missing: number; hired: number; approved_eur: number }[]
  platforms: { platform: string; found: number; interviewed: number; hired: number }[]
  waiting: number; spent_eur: number; spent_by_agent: Record<string, number>; approved_eur: number; limit_eur: number
  open_decisions: { id: string; kind: string; question: string; reason: string; options: Option[] }[]
  people: { required: number; missing: number; found: number; invited: number; interviewed: number; hired: number }
  avg_score: number | null
  plans: { text: string; region: string; start: string }[]
  directives: Directive[]
  latest: { agent: string; text: string; cost_eur: number; at: number }[]
  places: Place[]
  funnel: { found: number; contacted: number; replied: number; drafts: number; simulated: number; hired: number; cost_eur: number }
  experiments: Experiment[]
  learned: Learned[]
}
export type Learned = { id: string; rule: string; evidence: string; place?: string; example?: boolean }
export type Variant = { label: string; text: string; sent: number; replies: number; hires?: number }
export type Experiment = { id: string; at: number; place: string; variants: Variant[]; winner: number | null; round: number; example?: boolean }
export type Place = {
  place: string; found: number; contacted: number; replied: number; hired: number; cost_eur: number; cost_per_profile: number | null
  test: Experiment | null
}
export type Directive = { id: string; at: number; text: string; region: string; role: string; active: boolean }
export type Budget = { id: string; region: string; monthly_eur: number; note: string }
export type Turn = { role: 'user' | 'assistant'; content: string; done?: string[] }

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`/api/management/${path}`, { method, headers: { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
  if (!r.ok) throw new Error(`${method} ${path}: ${r.status}`)
  return r.json()
}

const changes = new EventTarget()
stream.addEventListener('message', () => changes.dispatchEvent(new Event('any')))

/** Lädt einen Pfad und lädt neu, sobald sich irgendetwas ändert. */
export function useLive<T>(path: string): T | null {
  const [data, setData] = useState<T | null>(null)
  useEffect(() => {
    let timer = 0
    const load = () => { clearTimeout(timer); timer = window.setTimeout(() => call<T>('GET', path).then(setData).catch(() => {}), 150) }
    load()
    changes.addEventListener('any', load)
    return () => { clearTimeout(timer); changes.removeEventListener('any', load) }
  }, [path])
  return data
}

export const addDirective = (d: Partial<Directive>) => call<Directive>('POST', 'directives', d)
export const updateDirective = (id: string, d: Partial<Directive>) => call<Directive>('PATCH', `directives/${id}`, d)
export const deleteDirective = (id: string) => call('DELETE', `directives/${id}`)
export const setBudget = (b: { region: string; monthly_eur: number; note?: string }) => call<Budget>('PUT', 'limits', b)

/** Ein Gespräch mit dem Chief Agent. `audience` bestimmt Ton und ob er etwas eintragen darf. */
export function useChief(audience: 'operator' | 'board') {
  const [turns, setTurns] = useState<Turn[]>([])
  const [busy, setBusy] = useState(false)
  // The server keeps the conversation (/api/chief/history), so leaving the page loses nothing.
  useEffect(() => {
    let gone = false
    fetch(`/api/chief/history?audience=${audience}`).then((r) => r.ok ? r.json() : null).then((h: { messages: { role: Turn['role']; text: string; done: string[] }[] } | null) => {
      if (!gone && h) setTurns((now) => now.length ? now : h.messages.map((m) => ({ role: m.role, content: m.text, done: m.done })))
    }).catch(() => {})
    return () => { gone = true }
  }, [audience])
  const ask = useCallback(async (text: string) => {
    const next: Turn[] = [...turns, { role: 'user', content: text }]
    setTurns(next)
    setBusy(true)
    try {
      const r = await call<{ reply: string; done: string[] }>('POST', 'chat', { audience, messages: next.map(({ role, content }) => ({ role, content })) })
      setTurns([...next, { role: 'assistant', content: r.reply, done: r.done }])
      return r.reply
    } catch {
      const reply = 'I cannot reach the server right now. Please try again in a moment.'
      setTurns([...next, { role: 'assistant', content: reply }])
      return reply
    } finally {
      setBusy(false)
    }
  }, [turns, audience])
  const fresh = useCallback(async () => {
    await fetch(`/api/chief/history/new?audience=${audience}`, { method: 'POST' })
    setTurns([])
  }, [audience])
  return { turns, busy, ask, fresh, reset: () => setTurns([]) }
}

type Recognition = { lang: string; interimResults: boolean; onresult: (e: { results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void; onend: () => void; onerror: () => void; start: () => void; stop: () => void }

/** Sprechen und Zuhören über den Browser. Geht in Chrome, Edge und Safari. */
export function useVoice(onSaid: (text: string) => void) {
  const Rec = (window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition }).SpeechRecognition
    ?? (window as unknown as { webkitSpeechRecognition?: new () => Recognition }).webkitSpeechRecognition
  const [listening, setListening] = useState(false)
  const [heard, setHeard] = useState('')
  const [speaking, setSpeaking] = useState(false)
  const rec = useRef<Recognition | null>(null)
  const said = useRef(onSaid)
  said.current = onSaid

  const listen = () => {
    if (!Rec) return
    speechSynthesis.cancel()
    const r = new Rec()
    r.lang = 'en-GB'
    r.interimResults = true
    let text = ''
    r.onresult = (e) => {
      text = Array.from(e.results).map((x) => x[0].transcript).join(' ')
      setHeard(text)
    }
    r.onend = () => { setListening(false); setHeard(''); if (text.trim()) said.current(text.trim()) }
    r.onerror = () => setListening(false)
    rec.current = r
    setListening(true)
    r.start()
  }
  const stop = () => rec.current?.stop()
  const speak = (text: string) => {
    speechSynthesis.cancel()
    const u = new SpeechSynthesisUtterance(text)
    u.lang = 'en-GB'
    u.rate = 1.02
    const voice = speechSynthesis.getVoices().find((v) => v.lang === 'en-GB') ?? speechSynthesis.getVoices().find((v) => v.lang.startsWith('en'))
    if (voice) u.voice = voice
    u.onstart = () => setSpeaking(true)
    u.onend = u.onerror = () => setSpeaking(false)
    speechSynthesis.speak(u)
  }
  const quiet = () => { speechSynthesis.cancel(); setSpeaking(false) }
  return { canListen: !!Rec, listening, heard, listen, stop, speaking, speak, quiet }
}

export const playDemo = () => call('POST', 'demo')
export const pct = (n: number) => `${Math.round(n * 100)}%`
export const eur = (n: number) =>
  n.toLocaleString('en-GB', { style: 'currency', currency: 'EUR', maximumFractionDigits: n < 100 && !Number.isInteger(n) ? 2 : 0 })
export const clock = (at: number) => new Date(at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })

/** How stressed the Chief Agent is (`GET /api/management/chief/health`). */
export type HealthItem = {
  type: 'decision' | 'mandate'; id: string; kind: string; question: string; reason: string; options: Option[]; recommended: number
  asked_by: string; short: string; deadline: string | null; slack_days: number | null; urgent: boolean; why: string
}
export type Health = {
  stress: number; mood: 'calm' | 'busy' | 'stressed'; waiting: number; urgent: number; overdue: number
  feedback_needed: number; learning_topics: number; headline: string; items: HealthItem[]
}
export const useHealth = () => useLive<Health>('chief/health')
