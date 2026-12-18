import { Check, CornerDownLeft, Lock, Undo2 } from 'lucide-react'
import '../motion/delegate.css'
import { euro } from '../api'
import { AgentTag, takeBack, topicName, upTo, type Way } from './EntscheidenMandate'

/** Der Weg jedes Agents: mit jeder Antwort rückt sein Name näher an das Feld, in dem er die kleinen Fragen selbst entscheidet. */
export function Wege({ ways, now }: { ways: Way[]; now?: Way }) {
  const climbing = ways.filter((w) => w.state !== 'human')
  const human = ways.filter((w) => w.state === 'human')
  return (
    <section className="hx-panel en-ways">
      <div className="en-climb">
        <div className="en-band" />
        <div className="en-head"><h2>Asks you</h2><h2>Learns what you agree to</h2><h2>Does the small ones itself</h2></div>
        {climbing.map((w) => <Lane key={`${w.asked_by}/${w.topic}`} way={w} now={w === now} />)}
      </div>
      {human.length > 0 && <div className="en-human">{human.map((w) => <Lane key={`${w.asked_by}/${w.topic}`} way={w} now={w === now} />)}</div>}
    </section>
  )
}

/** Stufen und Lücken wechseln sich ab: der Name steht immer in einer Lücke und verdeckt keine Stufe. */
const at = (slot: number, needed: number) => `calc((100% - var(--band)) * ${(slot + 0.5) / (2 * needed + 1)})`

function Lane({ way: w, now }: { way: Way; now: boolean }) {
  const yes = w.yeses.length
  const alone = w.state === 'alone'
  const place = alone ? 'calc(100% - var(--band))' : at(2 * yes, w.needed)
  return (
    <div className="en-way" data-state={w.state} data-now={now || undefined}>
      <b>{topicName(w.topic)}</b>
      <div className="en-road">
        {w.state !== 'human' && <>
          <i className="en-line" style={{ left: at(0, w.needed) }} />
          <i className="en-line en-line--done" style={{ left: at(0, w.needed), right: `calc(100% - ${place})` }} />
          {w.yeses.map((eur, i) => <span key={i} className="en-stop" data-done title={`You agreed to ${euro(eur)}`} style={{ left: at(2 * i + 1, w.needed) }}>{euro(eur)}</span>)}
          <Fan />
        </>}
        <span className="en-token" style={{ left: place }} title={w.state === 'human' ? 'A person is hired only by you' : undefined}><AgentTag name={w.asked_by} />{w.state === 'human' && <Lock size={14} />}</span>
        {alone && w.over.length > 0 && <span className="en-stop en-over" style={{ left: at(0, w.needed) }} title={`${euro(w.over.at(-1)!)} is more than ${euro(w.max_eur ?? 0)}, so it came to you`}><CornerDownLeft size={13} />{euro(w.over.at(-1)!)}</span>}
        {alone && (
          <span className="en-right" title={w.alone_count ? `${w.alone_count} decided alone so far, ${euro(w.alone_eur)} in total` : undefined}>
            <span className="en-alone">{w.alone.slice(-4).map((eur, i) => <i key={i} title={`Decided alone: ${euro(eur)}`}><Check size={12} />{euro(eur)}</i>)}</span>
            {upTo(w.max_eur ?? 0)}
            <button className="hx-btn hx-btn--sm hx-btn--ghost hx-btn--icon" title="Stop it deciding alone. It asks you from now on. Past decisions stay." aria-label="Stop it deciding alone" onClick={() => takeBack(w.mandate_id!)}><Undo2 size={15} /></button>
          </span>
        )}
      </div>
    </div>
  )
}

/** The FINDR line fans out into three nodes where the agent takes over. */
const Fan = () => (
  <svg className="en-fan" viewBox="0 0 40 28" aria-hidden="true">
    <path d="M0 14H14M14 14C22 14 22 4 32 4M14 14H32M14 14C22 14 22 24 32 24" />
    <circle cx="34" cy="4" r="2.5" /><circle cx="34" cy="14" r="2.5" /><circle cx="34" cy="24" r="2.5" />
  </svg>
)
