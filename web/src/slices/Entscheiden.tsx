import { useEffect, useRef, useState } from 'react'
import { Check, Play } from 'lucide-react'
import { euro, useItems, type Decision } from '../api'
import { useKeys } from '../keys'
import { Page, Panel } from '../ui'
import { choose, Frage } from './EntscheidenFrage'
import { AgentTag, allow, DEMO_AGENT, isExample, OfferCard, post, takeBack, useWays, what } from './EntscheidenMandate'
import { said, UndoButton, useHistory, Verlauf } from './EntscheidenVerlauf'
import { Next } from './EntscheidenNext'
import { Wege } from './EntscheidenWege'

export { MandateOffers } from './EntscheidenMandate'

/** So lange nach einem Wechsel in der Mitte zählt keine Taste: sonst trifft ein schneller Druck die nächste Frage. */
const KEY_PAUSE_MS = 500

export default function Entscheiden() {
  const decisions = useItems('decisions')
  const mandates = useItems('mandates')
  const { ways, demo } = useWays()
  const [picked, setPicked] = useState(location.hash.split('/').at(-1) ?? '')
  useEffect(() => {
    const link = () => setPicked(location.hash.split('/').at(-1) ?? '')
    addEventListener('hashchange', link)
    return () => removeEventListener('hashchange', link)
  }, [])
  const rows = useHistory()
  const [opened] = useState(() => Date.now() / 1000)
  const wayOf = (d: Decision) => ways.find((w) => w.asked_by === d.asked_by && w.topic === d.topic)

  const open = decisions.filter((d) => d.chosen === null).sort((a, b) => Number(isExample(a.asked_by)) - Number(isExample(b.asked_by)))
  const chosen = open.find((d) => d.id === picked)
  const offers = mandates.filter((m) => !m.active && (!demo || m.asked_by === DEMO_AGENT))
  const offer = chosen ? undefined : offers[0]
  const question = chosen ?? (offer ? undefined : demo ? open.find((d) => d.asked_by === DEMO_AGENT) : open[0])
  const waiting = open.filter((d) => d !== question)
  const last = decisions.at(-1)
  const justAlone = !offer && !question && last?.decided_by === 'mandat' ? last : undefined
  const now = offer ? ways.find((w) => w.mandate_id === offer.id) : question && wayOf(question)
  const fresh = rows.find((e) => e.undone_at === null && !e.agent && e.at > opened)

  const center = offer?.id ?? question?.id ?? ''
  useChoiceKeys(center, (n) => {
    if (offer) return n === 1 ? void allow(offer.id) : n === 2 ? void takeBack(offer.id) : undefined
    if (question && n <= question.options.length) choose(question, n - 1)
  })

  const play = () => { setPicked(''); post('demo') }
  return (
    <Page title="Decisions"
      actions={<button className="hx-btn" data-key="p" onClick={(e) => { e.currentTarget.blur(); play() }}><Play size={16} />Play the demo</button>}>
      <div className="hx-stack en-page">
        <div className={waiting.length > 0 ? 'two' : undefined}>
          <div className="en-main">
            {offer ? <OfferCard key={offer.id} mandate={offer} way={now} />
              : question ? <Frage key={question.id} decision={question} way={now} />
              : justAlone ? <DecidedAlone key={justAlone.id} decision={justAlone} />
              : demo ? <section className="hx-panel en-empty"><span className="hx-spinner" />The ad agent is working</section> : <Next />}
            {fresh && (
              <p className="en-fresh" role="status"><Check size={16} /><span>{said(fresh)}</span>
                <UndoButton key={fresh.key} entry={fresh} onUndone={setPicked} /></p>
            )}
          </div>
          {waiting.length > 0 && (
            <Panel title="Also waiting">
              <ul className="en-list">{waiting.map((d) => (
                <li key={d.id}><button data-row onClick={() => setPicked(d.id)}>{d.question}</button></li>
              ))}</ul>
            </Panel>
          )}
        </div>
        <Wege ways={ways} now={now} />
        <Verlauf rows={rows} onUndone={setPicked} />
      </div>
    </Page>
  )
}

function useChoiceKeys(center: string, act: (n: number) => void) {
  const since = useRef(0)
  useEffect(() => { since.current = performance.now() }, [center])
  const press = (n: number) => {
    if (performance.now() - since.current < KEY_PAUSE_MS) return
    since.current = performance.now()
    act(n)
  }
  useKeys(Object.fromEntries([1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => [n, () => press(n)])))
}

/** Was ein Agent gerade ohne Frage entschieden hat, solange nichts anderes offen ist. */
const DecidedAlone = ({ decision: d }: { decision: Decision }) => (
  <section className="hx-panel en-ask" role="status">
    <p className="en-asks"><AgentTag name={d.asked_by} />{[what(d), 'decided alone'].filter(Boolean).join(', ')}</p>
    <h2>{d.question}</h2>
    <p className="en-did"><Check size={20} />{[d.options[d.chosen!].label, d.options[d.chosen!].cost_eur > 0 && euro(d.options[d.chosen!].cost_eur)].filter(Boolean).join(', ')}</p>
  </section>
)
