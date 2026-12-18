import { useEffect, useState } from 'react'
import { Check } from 'lucide-react'
import { euro, update, useItems, type Decision, type Mandate } from '../api'
import './entscheiden.css'

/** Wie weit ein Agent bei einer Art Frage ist, gerechnet am Server. */
export type Way = {
  asked_by: string; topic: string; state: 'asks' | 'offered' | 'alone' | 'human'; yeses: number[]; needed: number
  max_eur: number | null; mandate_id: string | null; alone_count: number; alone_eur: number; alone: number[]; over: number[]
}

export const DEMO_AGENT = 'Ad agent (demo)'

const AGENTS: Record<string, string> = { suche: 'Search', auswertung: 'Forecast', gespraech: 'Interviewer', management: 'Management', chef: 'Search Lead', scout: 'Scout', sourcer: 'Sourcer', pruefer: 'Checker', kanal: 'Channels' }
const TOPICS: Record<string, string> = { Stellenanzeige: 'Publishing a job ad', Dauerbudget: 'Standing budget', 'move budget': 'Changing the plan' }
const KINDS = { hire: 'Hiring', budget: 'Budget', shift: 'Changing the plan', other: '' }
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

export const isExample = (askedBy: string) => askedBy.endsWith('(demo)')
export const agentName = (s: string) => { const name = s.replace(/ \(demo\)$/, ''); return capital(AGENTS[name] ?? name) }
export const topicName = (s: string) => capital(TOPICS[s] ?? s)
export const who = (d: Decision) => (d.asked_by ? agentName(d.asked_by) : d.kind === 'hire' ? 'Interviewer' : 'An agent')
export const what = (d: Decision) => (d.topic ? topicName(d.topic) : KINDS[d.kind])
export const mine = (d: Decision) => d.kind === 'hire' || !d.reversible
export const upTo = (eur: number) => (eur > 0 ? `up to ${euro(eur)}` : 'at no cost')

export const post = (path: string) => fetch(`/api/entscheiden/${path}`, { method: 'POST' })
export const takeBack = (mandateId: string) => post(`zuruecknehmen/${mandateId}`)
export const allow = (mandateId: string) => update('mandates', mandateId, { active: true })

export function useWays(): { ways: Way[]; demo: boolean } {
  const decisions = useItems('decisions')
  const mandates = useItems('mandates')
  const [state, setState] = useState<{ ways: Way[]; demo: boolean }>({ ways: [], demo: false })
  useEffect(() => {
    let stale = false
    fetch('/api/entscheiden/wege').then((r) => r.json()).then((s) => stale || setState(s))
    return () => { stale = true }
  }, [decisions, mandates])
  return state
}

export const AgentTag = ({ name }: { name: string }) => <span className="en-agent">{agentName(name)}</span>

/** `alone`: ohne den Weg daneben, darum nennt die Karte dann auch, woher der Vorschlag kommt. */
export const OfferCard = ({ mandate: m, way, alone }: { mandate: Mandate; way?: Way; alone?: boolean }) => (
  <section className="hx-panel en-ask en-offer">
    <p className="en-asks"><AgentTag name={m.asked_by} />{topicName(m.topic)}</p>
    <h2>{m.max_eur > 0 ? `Let it handle these up to ${euro(m.max_eur)}?` : 'Let it handle these when they cost nothing?'}</h2>
    <p className="hx-ink-2">
      {way && m.max_eur > 0 && `You agreed to ${new Intl.ListFormat('en-GB').format(way.yeses.map(euro))}. `}
      {m.max_eur > 0 ? 'Anything more expensive' : 'Anything that costs money'} still comes to you.
    </p>
    <div className="hx-row">
      <button className="hx-btn hx-btn--primary" data-key={alone ? undefined : 1} onClick={() => allow(m.id)}><Check size={16} />Yes, {upTo(m.max_eur)}</button>
      <button className="hx-btn" data-key={alone ? undefined : 2} onClick={() => takeBack(m.id)}>No, keep asking me</button>
    </div>
  </section>
)

/** Alle offenen Vorschläge, zum Einbetten auf jeder Seite. Ohne Vorschlag bleibt die Stelle leer. */
export function MandateOffers() {
  const offers = useItems('mandates').filter((m) => !m.active)
  const { ways } = useWays()
  return offers.map((m) => <OfferCard key={m.id} mandate={m} way={ways.find((w) => w.mandate_id === m.id)} alone />)
}
