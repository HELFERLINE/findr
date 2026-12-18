import { useState } from 'react'
import { Check, X } from 'lucide-react'
import { update } from '../../api'
import { Parts } from '../../ui'
import Orb from './Orb'
import { eur, useHealth, type Health, type HealthItem } from './data'

const MOOD = { calm: 'calm', busy: 'busy', stressed: 'stressed' }
const TONE = { calm: 'ok', busy: 'warning', stressed: 'critical' }

const failed = (e: unknown) => alert(`That did not go through: ${e instanceof Error ? e.message : e}`)
const allow = (id: string) => update('mandates', id, { active: true }).catch(failed)
const notYet = (id: string) => fetch(`/api/entscheiden/zuruecknehmen/${id}`, { method: 'POST' }).then((r) => { if (!r.ok) throw new Error(`${r.status}`) }).catch(failed)

function due(x: HealthItem) {
  if (x.slack_days === null) return null
  if (x.slack_days < 0) return <span className="hx-badge" data-tone="critical">Overdue by {-x.slack_days} days</span>
  const when = x.slack_days === 0 ? 'today' : x.slack_days === 1 ? 'tomorrow' : new Date(x.deadline!).toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
  return <span className="hx-badge" data-tone={x.urgent ? 'warning' : ''}>{x.urgent ? 'Urgent' : 'Due'} {when}</span>
}

/** The most pressing things the Chief Agent waits for, each answerable with one click (decisions and mandates). */
export function HealthList({ h, limit = 6 }: { h: Health; limit?: number }) {
  if (!h.items.length) return <p className="hx-ink-2">Nothing is waiting for you. The agents carry on alone.</p>
  return (
    <ul className="health__list">
      {h.items.slice(0, limit).map((x) => (
        <li key={x.id} data-urgent={x.urgent || undefined}>
          <div className="hx-row">
            <b>{x.question}</b>
            <span className="hx-spacer" />
            {due(x)}
          </div>
          <p className="hx-ink-2">{x.why ? `${x.why}. ` : ''}{x.reason}</p>
          <div className="health__answers">
            {x.type === 'decision' && x.options.map((o, i) => (
              <button key={o.label} className={`hx-btn hx-btn--sm${i === x.recommended ? ' hx-btn--primary' : ''}`} onClick={() => update('decisions', x.id, { chosen: i }).catch(failed)}>
                {i === x.recommended && <Check size={14} />}<Parts of={[o.label, o.cost_eur > 0 && eur(o.cost_eur), o.weeks > 0 && `${o.weeks} ${o.weeks === 1 ? 'week' : 'weeks'}`]} />
              </button>
            ))}
            {x.type === 'mandate' && <>
              <button className="hx-btn hx-btn--sm hx-btn--primary" onClick={() => allow(x.id)}><Check size={14} />Allow</button>
              <button className="hx-btn hx-btn--sm" onClick={() => notYet(x.id)}>Not yet</button>
            </>}
          </div>
        </li>
      ))}
    </ul>
  )
}

/** The Chief Agent's health at a glance: the orb gets restless, faster and brighter with stress, green to yellow to red.
 *  `big` for the kiosk: a click opens what is waiting, answerable right there. For operators a click opens the Decisions tab. */
export default function ChiefHealth({ big = false }: { big?: boolean }) {
  const h = useHealth()
  const [open, setOpen] = useState(false)
  if (!h) return null
  const percent = Math.round(h.stress * 100)
  return (
    <>
      <button className={`health${big ? ' health--big' : ''}`} data-mood={h.mood} onClick={() => big ? setOpen(true) : (location.hash = '#organization/decisions')} aria-label={`Chief Agent: ${h.headline}. Show what is waiting.`}>
        <span className="health__orb"><Orb size={big ? 112 : 64} stress={h.stress} /></span>
        <span className="health__text">
          <span className="health__label" title={`Stress ${percent}%`}><Parts of={['Chief Agent', <span data-tone={TONE[h.mood]}>{MOOD[h.mood]}</span>]} /></span>
          <b className="health__headline">{h.headline}</b>
        </span>
      </button>
      {open && (
        <div className="health__dialog mc" role="dialog" aria-label="Waiting for you" onClick={(e) => e.target === e.currentTarget && setOpen(false)}>
          <div className="health__sheet">
            <header className="hx-row">
              <span className="health__orb"><Orb size={56} stress={h.stress} /></span>
              <div>
                <h2>Waiting for you</h2>
                <p className="hx-ink-2">{h.headline}</p>
              </div>
              <span className="hx-spacer" />
              <a className="hx-btn" href="#organization/decisions">All decisions</a>
              <button className="hx-btn hx-btn--ghost" onClick={() => setOpen(false)}><X size={16} />Close</button>
            </header>
            <HealthList h={h} />
          </div>
        </div>
      )}
    </>
  )
}
