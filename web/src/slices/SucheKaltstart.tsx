import { Check, Circle, CircleSlash, Globe, Play, X } from 'lucide-react'
import { useState, type FormEvent } from 'react'
import { euro, useItems, type Feasibility, type Kaltstart, type Need, type Step } from '../api'
import { Badge, FromAgent, Panel } from '../ui'
import { ActionError, postJson, useAction } from './useAction'

const verdicts: Record<Feasibility['verdict'], [string, string]> = {
  realistisch: ['ok', 'Enough'], knapp: ['warning', 'Just enough'], unrealistisch: ['critical', 'Not enough'],
}

const StepIcon = ({ status }: { status: Step['status'] }) =>
  status === 'laeuft' ? <span className="hx-spinner" aria-label="running" /> :
  status === 'fertig' ? <Check size={16} color="var(--ok)" className="no-shrink" /> :
  status === 'fehler' ? <X size={16} color="var(--critical)" /> :
  status === 'uebersprungen' ? <CircleSlash size={16} /> : <Circle size={16} className="hx-ink-2" />

/** A run that has said "running" for over five minutes hangs (a server restart, say): free the button again. */
export const isRunning = (run?: Kaltstart) => run?.status === 'laeuft' && Date.now() / 1000 - run.at < 300

/** The one sentence that starts the agents: the first and largest thing on the page. */
export function SucheSatz({ need }: { need?: Need }) {
  const run = useItems('kaltstarts').at(-1)
  const [typed, setText] = useState<string | null>(null)
  const [url, setUrl] = useState<string | null>(null)
  const action = useAction()
  const text = typed ?? run?.text ?? (need ? `${need.required - need.available} ${need.role}s in ${need.region} for evenings and weekends` : '')
  const starting = action.busy === 'kaltstart'
  const start = (e: FormEvent) => {
    e.preventDefault()
    action.run('kaltstart', () => postJson('/api/suche/kaltstart', { text, url: url ?? '' }, 15000))
  }
  return (
    <form className="satz" onSubmit={start}>
      <label htmlFor="satz">Who do you need?</label>
      <div className="satz__row">
        <input id="satz" className="hx-input" placeholder="20 riders for evenings and weekends from January" value={text} onChange={(e) => setText(e.target.value)} required data-key="e" />
        <button className="hx-btn hx-btn--primary" disabled={starting || isRunning(run)} data-key="r" title="The agents read the sentence, check the market and start looking. They ask you before they spend extra money or hire.">
          {starting || isRunning(run) ? <span className="hx-spinner" /> : <Play size={18} />}{starting ? 'Starting …' : isRunning(run) ? 'Working …' : 'Start the agents'}
        </button>
      </div>
      {url === null
        ? <button type="button" className="hx-btn hx-btn--ghost hx-btn--sm self-start" onClick={() => setUrl('')} data-key="w" title="The agents read what you offer and pay on your website, so you do not have to type it."><Globe size={14} />Add company website</button>
        : <input className="hx-input satz__url" type="url" aria-label="Company website" placeholder="https://" value={url} onChange={(e) => setUrl(e.target.value)} autoFocus />}
      <ActionError error={action.error} />
    </form>
  )
}

/** How the latest sentence became a search: the steps, and whether writing to people is enough. */
export function SucheAufbau({ run }: { run: Kaltstart }) {
  const checks = useItems('feasibility')
  const decisions = useItems('decisions')
  const feas = run.need_id ? checks.find((f) => f.need_id === run.need_id) : undefined
  const budget = run.need_id ? decisions.findLast((d) => d.need_id === run.need_id && d.kind === 'budget') : undefined
  return (
        <div className="two">
          <Panel title={`“${run.text}”`} meta={run.status === 'fehler' && <Badge tone="critical">Stopped with an error</Badge>}>
            <ol className="hx-stack">
              {run.steps.map((s) => (
                <li key={s.key} className="hx-row items-start">
                  <StepIcon status={s.status} />
                  <span className="hx-cell-lines">
                    <span className={s.status === 'offen' ? 'hx-ink-2' : 'strong'}>{s.label}{s.key === 'bedarf' && s.status === 'fertig' && <a className="hx-link ms-2" href={`#auswertung/${run.need_id ?? ""}`}>See the forecast</a>}{s.key === 'bedarf' && budget && budget.chosen !== null && <a className="hx-link ms-2" href="#entscheiden">{euro(budget.options[budget.chosen].cost_eur)} approved</a>}</span>
                    {s.detail && <span className="ws-normal"><FromAgent>{s.detail}</FromAgent></span>}
                  </span>
                </li>
              ))}
            </ol>
          </Panel>
          <div className="hx-stack">
            {feas ? (
              <Panel title="Is writing to people enough, without ads?" meta={<Badge tone={verdicts[feas.verdict][0]}>{verdicts[feas.verdict][1]}</Badge>}>
                <FromAgent>{feas.summary}</FromAgent>
                <dl className="hx-kv">
                  <div><dt>Needed</dt><dd>{feas.numbers.gap}</dd></div>
                  <div><dt>Suitable people nearby</dt><dd>{Number(feas.numbers.pool).toLocaleString('en-GB')} of {Number(feas.numbers.population).toLocaleString('en-GB')} ({feas.numbers.catchment})</dd></div>
                  <div><dt>Others hiring now</dt><dd>{feas.numbers.open_jobs} openings</dd></div>
                  <div><dt>Your wage</dt><dd>{euro(Number(feas.numbers.own_wage))}</dd></div>
                  <div><dt>Competitor wages</dt><dd>{[...new Set([feas.numbers.wage_min ?? feas.numbers.market_wage, feas.numbers.wage_max ?? feas.numbers.market_wage].map((w) => euro(Number(w))))].join(' to ')}</dd></div>
                  <div><dt>Monthly budget left</dt><dd>{euro(Number(feas.numbers.budget_left))}</dd></div>
                </dl>
                {feas.reasons.length > 0 && <details><summary className="hx-ink-2 clickable">Why</summary><div className="hx-stack mt-2">{feas.reasons.map((r) => <FromAgent key={r}>{r}</FromAgent>)}</div></details>}
              </Panel>
            ) : (
              <Panel title="Is writing to people enough, without ads?"><p className="hx-ink-2">Waiting for market and wages.</p></Panel>
            )}
          </div>
        </div>
  )
}
