import { Parts } from '../../ui'
import { eur, pct, type Overview } from './data'

/** Green is on plan, yellow needs attention, red is short or over. The kiosk always says the word. */
function mark(required: number, got: number, edges: [number, string, string][]): [string, string] {
  if (!required && !got) return ['', edges[0][2]]
  const ratio = required ? got / required : Infinity
  for (const [min, tone, word] of edges) if (ratio >= min) return [tone, word]
  return ['critical', 'Short']
}
const staffMark = (required: number, staffed: number): [string, string] => required
  ? mark(required, staffed, [[0.9, 'ok', 'On plan'], [0.5, 'warning', 'Attention']])
  : ['', 'No target']
const replyMark = (contacted: number, replied: number): [string, string] => contacted
  ? mark(contacted, replied, [[0.2, 'ok', 'On plan'], [0.08, 'warning', 'Attention'], [0, 'critical', 'Low']])
  : ['', 'No replies yet']
/** Small spending comes out of the monthly allowance, so it is fine before any hiring budget is approved. */
const spendMark = (spent: number, approved: number): [string, string] => {
  if (!approved && !spent) return ['', 'No budget']
  if (!approved || spent > approved) return ['critical', 'Over']
  if (spent / approved >= 0.85) return ['warning', 'Attention']
  return ['ok', 'On plan']
}

/** The four numbers leadership and operators look at first. Same words and order in the kiosk and the Overview. */
export default function Figures({ o, marked = false }: { o: Overview; marked?: boolean }) {
  const p = o.people, f = o.funnel
  const staffed = p.required - p.missing
  const badge = ([tone, word]: [string, string]) => marked ? <em className="hx-badge" data-tone={tone || undefined}>{word}</em> : null
  const tone = ([t]: [string, string]) => (marked && t ? t : undefined)
  const staff = staffMark(p.required, staffed)
  const reply = replyMark(f.contacted, f.replied)
  const spend = spendMark(o.spent_eur, o.approved_eur + o.limit_eur)
  return (
    <section className="kiosk__figures">
      <div><span>Staffed{badge(staff)}</span><b className="neon" data-tone={tone(staff)}>{pct(p.required ? Math.min(1, staffed / p.required) : 0)}</b><small>{staffed} of {p.required} people</small></div>
      <div><span>Profiles found</span><b>{f.found}</b><small>{f.found ? `${eur(f.cost_eur / f.found)} each` : 'none yet'}</small></div>
      <div><span>Messages → replies{badge(reply)}</span><b data-tone={tone(reply)}>{f.contacted}<em> → {f.replied}</em></b><small><Parts of={[f.drafts > 0 && `${f.drafts} ${f.drafts === 1 ? 'draft' : 'drafts'} not sent yet`, `${p.hired} hired`]} /></small></div>
      <div><span>Spent{badge(spend)}</span><b data-tone={tone(spend)}>{eur(o.spent_eur)}</b><small><Parts of={[o.approved_eur > 0 && `of ${eur(o.approved_eur)} hiring budget`, o.limit_eur && `${eur(o.limit_eur)} a month allowed`]} /></small></div>
    </section>
  )
}

/** Regions with a plan come first; the rest is one line. */
export function splitRegions(o: Overview) {
  const active = (r: Overview['regions'][number]) => r.required + r.plans + r.found + r.hired > 0
  const planned = o.regions.filter(active)
  const idle = o.regions.filter((r) => !active(r))
  return { planned, idle, idleText: idle.length ? `Nothing planned yet in ${idle.map((r) => r.region).join(', ')}` : '' }
}
