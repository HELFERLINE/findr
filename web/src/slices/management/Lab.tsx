import { Check, FlaskConical } from 'lucide-react'
import { Parts } from '../../ui'
import { pct, type Experiment } from './data'

const rate = (v: { sent: number; replies: number }) => (v.sent ? v.replies / v.sent : 0)

/** Every test with its two messages side by side: who answered more, and which one stays. Real tests first. */
export function Duels({ tests, limit = 9 }: { tests: Experiment[]; limit?: number }) {
  const list = tests.slice(0, limit)
  return (
    <div className="duels">
      {list.map((t) => {
        const best = Math.max(0.01, ...t.variants.map(rate))
        return [
          <section key={t.id} className="duel">
            <h3>{t.place}{t.winner === null && <span>still running</span>}</h3>
            {t.variants.map((v, i) => (
              <div key={v.label} className="duel__side" data-win={t.winner === i || undefined}>
                <b>{v.label}{t.winner === i && <><Check size={14} />chosen</>}</b>
                <span className="duel__rate" title={`${v.replies} of ${v.sent} answered`}>{v.sent ? pct(rate(v)) : '–'}</span>
                <p title={v.text}>{v.text.replace('{name}', 'Anna')}</p>
                <span className="lab__bar"><i style={{ width: `${(100 * rate(v)) / best}%` }} /></span>
              </div>
            ))}
          </section>,
        ]
      })}
    </div>
  )
}

/** Outreach lab: every text is A/B tested, the agent keeps the winner and pits its next idea against it. */
export default function Lab({ tests, limit = 4 }: { tests: Experiment[]; limit?: number }) {
  const decided = tests.filter((t) => t.winner !== null).length
  const sent = tests.reduce((s, t) => s + t.variants.reduce((a, v) => a + v.sent, 0), 0)
  if (!tests.length) return <p className="hx-ink-2">No outreach tests yet.</p>
  return (
    <div className="lab">
      <p className="lab__sum"><FlaskConical size={16} /><Parts of={[<><b>{tests.length - decided}</b> running</>, <><b>{decided}</b> decided</>, <><b>{sent}</b> sent</>]} /></p>
      {tests.slice(0, limit).map((t) => {
        const best = Math.max(0.01, ...t.variants.map(rate))
        return (
          <div key={t.id} className="lab__test" data-won={t.winner !== null || undefined}>
            <div className="hx-row"><b>{t.place}</b><span className="hx-ink-2">round {t.round}</span><span className="hx-spacer" />
              {t.winner !== null ? <span className="hx-badge" data-tone="ok"><Check size={12} />Winner picked</span> : null}
            </div>
            {t.variants.map((v, i) => (
              <div key={v.label} className="lab__variant" data-win={t.winner === i || undefined} title={v.text}>
                <span className="lab__label">{v.label}</span>
                <span className="lab__bar"><i style={{ width: `${(100 * rate(v)) / best}%` }} /></span>
                <span className="lab__rate">{v.sent ? pct(rate(v)) : '–'}</span>
                <span className="lab__n">{v.replies}/{v.sent}</span>
              </div>
            ))}
            {t.variants.filter((v) => v.hires).map((v) => <p key={v.label} className="hx-ink-2">“{v.label}” led to {v.hires} {v.hires === 1 ? 'hire' : 'hires'}</p>)}
          </div>
        )
      })}
    </div>
  )
}
