import { PlatformName } from '../platforms/Platform'
import { useState } from 'react'
import { ArrowRight, Check, Sparkles, X } from 'lucide-react'
import { euro } from '../api'
import { channelName, Person, Tip, weeks, type Channel, type Move, type Now, type Situation } from './AuswertungTeile'

/** Der Vorschlag, den Plan zu ändern, und je Kanal die Gespräche und was eine Einstellung kostet: erwartet und heute. */
export function Kanaele({ now, after, move, answer, busy, locked }: { now: Now; after?: Situation; move: Move | null; answer: (i: number) => void; busy: boolean; locked: boolean }) {
  const [taken, setTaken] = useState<{ id: string; of: string; text: string } | null>(null)
  const of = `${now.region}/${now.role}`
  const take = (i: number) => {
    const short = (key: string) => now.channels.find((c) => c.key === key)!.short
    setTaken(i === 0 ? { id: move!.decision_id, of, text: `Plan changed: ${move!.count} through ${short(move!.target)} instead of ${short(move!.source)}.` } : null)
    answer(i)
  }
  const other = (key: string) => after?.channels.find((c) => c.key === key)
  const from = (c: Channel) => (after ? c.eur_per_hire : c.assumed_eur_per_hire)
  const to = (c: Channel) => (after ? other(c.key) ?? c : c).eur_per_hire
  const rows = [...now.channels].sort((a, b) => to(a) - to(b))
  const prices = rows.map((c) => Math.max(from(c), to(c))).sort((a, b) => b - a)
  const cut = prices.length > 1 && prices[0] > 2.5 * prices[1]  // ein Ausreißer drückt sonst alle anderen Balken auf null
  const full = cut ? prices[1] * 1.3 : prices[0]
  return (
    <>
      {taken && taken.of === of && taken.id !== move?.decision_id && <p className="aw-taken" role="status"><Check size={16} />{taken.text}</p>}
      {move && !after && <Proposal now={now} move={move} answer={take} busy={busy} locked={locked} />}
      <div className="aw-learn">
        {rows.map((c) => {
          const [was, is] = [from(c), to(c)]
          const known = c.talks > 0
          const off = !!after && !other(c.key)
          const tone = was === is ? '' : is < was ? 'down' : 'up'
          return (
            <div key={c.key} className={`aw-lrow ${off ? 'off' : ''}`}>
              <span className="aw-lname" title={c.name}><PlatformName>{channelName(c)}</PlatformName></span>
              <Talks c={c} />
              <span className="aw-cost">
                <span className="aw-costbar" aria-hidden>
                  <i className={tone} style={{ width: `${Math.min(100, (100 * is) / full)}%` }} />
                  {tone && <i className="was" style={{ left: `${Math.min(100, (100 * was) / full)}%` }} />}
                  {cut && is > full && <i className="cut" />}
                </span>
                <span className="aw-price" data-guess={!known || undefined} title={!known ? 'No interviews there yet.' : tone ? `${after ? 'Before' : 'We expected'}: ${euro(was)}` : undefined}>{off ? 'off' : <>{tone && <s>{euro(was)}</s>}<b className={tone}>{known ? '' : 'about '}{euro(is)}</b></>}</span>
              </span>
            </div>
          )
        })}
      </div>
    </>
  )
}

const Talks = ({ c }: { c: Channel }) => (
  <span className="aw-talks" role="img" aria-label={c.talks ? `${c.passed} of ${c.talks} interviews went well` : 'No interviews yet'} title={c.talks ? `${c.passed} of ${c.talks} interviews went well` : 'No interviews yet'}>
    {Array.from({ length: c.talks }, (_, i) => (i < c.passed ? <Check key={i} className="good" size={20} /> : <X key={i} className="bad" size={20} />))}
  </span>
)

/** Was der Agent vorschlägt, als Satz und als Plan vorher und nachher. */
function Proposal({ now, move, answer, busy, locked }: { now: Now; move: Move; answer: (i: number) => void; busy: boolean; locked: boolean }) {
  const channel = (key: string) => now.channels.find((c) => c.key === key)!
  const [source, target] = [channel(move.source), channel(move.target)]
  const facts = [
    move.save_cost_eur !== 0 && `${euro(Math.abs(move.save_cost_eur))} ${move.save_cost_eur > 0 ? 'less' : 'more'} for hiring`,
    move.save_lost_eur !== 0 && `${euro(Math.abs(move.save_lost_eur))} ${move.save_lost_eur > 0 ? 'less' : 'more'} lost by starting late`,
    move.weeks_earlier !== 0 && `all found ${weeks(Math.abs(move.weeks_earlier))} ${move.weeks_earlier > 0 ? 'sooner' : 'later'}`,
  ].filter(Boolean)
  const row = (c: Channel, change: number) => {
    const left = now.plan!.hires.find((h) => h.key === c.key)?.count ?? 0
    const hired = (now.planned[c.key] ?? 0) - left
    const people = (n: number, extra = 0) => (
      <span className="aw-seats">
        <b>{hired + n + extra}</b>
        {Array.from({ length: hired }, (_, i) => <Person key={`h${i}`} state="hired" />)}
        {Array.from({ length: n }, (_, i) => <Person key={i} />)}
        {extra > 0 && <span className="aw-added">{Array.from({ length: extra }, (_, i) => <Person key={i} />)}</span>}
      </span>
    )
    return (
      <div className="aw-swap__row">
        <span><b><PlatformName>{channelName(c)}</PlatformName></b></span>
        {people(left)}<ArrowRight size={16} aria-label="becomes" />{people(left + Math.min(change, 0), Math.max(change, 0))}
      </div>
    )
  }
  const anyHired = now.hired > 0
  return (
    <section className="aw-offer" aria-label="Suggested change to your plan">
      <p className="aw-offer__ask"><Sparkles size={18} /><span>{move.question}</span></p>
      <div className="aw-offer__body">
        <div className="aw-offer__gain" title={facts.join('\n')}><p className="aw-save">{euro(move.save_eur)}</p><b>{facts.length > 1 ? 'saved' : move.save_cost_eur ? 'saved on hiring' : 'less lost by starting late'}</b>{move.weeks_earlier > 0 && <span>and {weeks(move.weeks_earlier)} sooner</span>}</div>
        <div className="aw-swap">
          <div className="aw-swap__row aw-swap__head"><span /><span>Your plan now</span><span /><span>After the change</span></div>
          {row(source, -move.count)}
          {row(target, move.count)}
          {anyHired && <p className="aw-swap__note"><Person state="hired" />Already hired. They stay.</p>}
        </div>
      </div>
      <div className="aw-offer__do">
        <Tip k="m" text={`Changes your plan: ${euro(move.amount_eur)} of the budget goes to ${target.short}.${anyHired ? '' : ' Nobody is hired yet, so this affects no one.'}`}><button className="hx-btn hx-btn--primary" disabled={locked} onClick={() => answer(0)}>{busy ? <span className="hx-spinner" /> : <Check size={16} />}Find {move.count} through {target.short}</button></Tip>
        <Tip k="x" text="Nothing changes. The agent asks again after more interviews."><button className="hx-btn" disabled={locked} onClick={() => answer(1)}><X size={16} />Keep my plan</button></Tip>
      </div>
    </section>
  )
}
