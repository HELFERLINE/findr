import { COUNTRIES, PLANS, TODAY } from '../data/europe'
import type { Overview } from '../slices/management/data'

/** One expansion (country) or task (region staffing) with its plan, measured against today. */
export type Item = {
  id: string; name: string; kind: 'Expansion' | 'Task'; weight: number
  actual: number; expected: number; days: number; budget: number; spent: number
}
export type Tone = 'ok' | 'serious' | 'critical'
export type Progress = {
  items: Item[]; overall: number; expected: number
  days: number; time: { tone: Tone; label: string }
  over: number; cost: { tone: Tone; label: string }
  spent: number; budget: number
}

const DAY = 86400000
const t = (d: string) => new Date(`${d.slice(0, 10)}T12:00:00Z`).getTime()
const clamp = (n: number) => Math.max(0, Math.min(1, n))

/** Overall progress of all launched expansions and tasks; time status from plan dates, cost status pro rata to progress. */
export function compute(o: Overview | null): Progress {
  const now = t(TODAY)
  const items: Item[] = []
  for (const c of COUNTRIES) {
    if (c.status === 'not_planned') continue
    const p = PLANS.find((x) => x.country === c.code)
    const dates = (p?.phases ?? []).map((ph) => t(ph.date)).filter(Number.isFinite)
    const from = dates.length ? Math.min(...dates) : now
    const to = dates.length ? Math.max(...dates) : now
    const span = Math.max(DAY, to - from)
    const actual = clamp(c.progress / 100)
    const expected = clamp((now - from) / span)
    items.push({
      id: c.code, name: c.name, kind: 'Expansion', weight: p?.budget_eur || 1, actual, expected,
      days: Math.round(((expected - actual) * span) / DAY), budget: p?.budget_eur ?? 0, spent: p?.spent_eur ?? 0,
    })
  }
  for (const r of o?.regions ?? []) {
    if (!r.required && !r.plans) continue
    // A staffing task runs 90 days up to its start date and should be complete by then.
    const start = r.start ? t(r.start) : now + 90 * DAY
    const from = start - 90 * DAY
    const actual = clamp(r.progress)
    const expected = clamp((now - from) / (90 * DAY))
    items.push({
      id: `r-${r.region}`, name: r.region, kind: 'Task', weight: Math.max(r.approved_eur, r.limit_eur ?? 0, r.required * 500, 1),
      actual, expected, days: Math.round((expected - actual) * 90), budget: Math.max(r.approved_eur, r.limit_eur ?? 0), spent: 0,
    })
  }
  const w = items.reduce((a, i) => a + i.weight, 0) || 1
  const avg = (f: (i: Item) => number) => items.reduce((a, i) => a + f(i) * i.weight, 0) / w
  const overall = avg((i) => i.actual)
  const expected = avg((i) => i.expected)
  // Headline agrees with the list (most behind first): with three or more late items, the delay is their average.
  const late = items.filter((i) => i.days > 7)
  const days = late.length >= 3 && late.length
    ? Math.round(late.reduce((x, i) => x + i.days, 0) / late.length)
    : Math.round(avg((i) => i.days))

  // Agents' spend counts against the approved task budgets; expansion plans carry their own spend.
  const spent = items.reduce((a, i) => a + i.spent, 0) + (o?.spent_eur ?? 0)
  const budget = items.reduce((a, i) => a + i.budget, 0) + (o ? Math.max(0, o.approved_eur - items.filter((i) => i.kind === 'Task').reduce((a, i) => a + i.budget, 0)) : 0)
  const due = items.reduce((a, i) => a + i.budget * i.actual, 0)
  const over = due > 0 ? Math.round((spent / due - 1) * 100) : 0

  const time = days > 7 ? { tone: 'serious' as Tone, label: `${days} days behind` }
    : days < -7 ? { tone: 'ok' as Tone, label: `${-days} days ahead` } : { tone: 'ok' as Tone, label: 'On track' }
  const cost = over > 5 ? { tone: 'critical' as Tone, label: `+${over}% over` }
    : over < -5 ? { tone: 'ok' as Tone, label: `${-over}% under` } : { tone: 'ok' as Tone, label: 'On budget' }
  items.sort((a, b) => b.days - a.days)
  return { items, overall, expected, days, time, over, cost, spent, budget }
}
