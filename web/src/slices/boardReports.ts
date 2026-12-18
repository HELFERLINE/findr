import type { Activity, Channel, Decision, Mission } from '../api'
import { euro } from '../api'
import type { Health, Overview } from './management/data'

export type ReportKind = 'costs' | 'behind' | 'need'
export type ReportLine = { group?: string; label: string; value: string; href?: string }
export type Report = { title: string; lines: ReportLine[]; note?: string }

const NAMES: Record<string, string> = {
  management: 'Chief', chef: 'Search Lead', scout: 'Scout', sourcer: 'Sourcer', pruefer: 'Checker',
  kanal: 'Channels', auswertung: 'Forecast', gespraech: 'Interviewer', suche: 'Search',
}

export const agentName = (key: string) => NAMES[key] ?? key

/** Monday 00:00 local, in seconds. The activity log has no week field, so "this week" is this window. */
export function weekStart(): number {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return d.getTime() / 1000
}

const money = (n: number) => euro(Math.round(n * 100) / 100)

export function focusRegion(text: string, regions: { region: string }[]): string | null {
  const q = text.toLowerCase()
  return regions.find((r) => r.region && q.includes(r.region.toLowerCase()))?.region ?? null
}

export function isQuestion(text: string): boolean {
  const q = text.trim().toLowerCase()
  return q.endsWith('?') || /^(should|what|where|how|which|who|when|why|sollen|soll|wo|was|wie|welche)\b/.test(q)
}

/** Which live reports a free-text question is asking for. Empty means it is an instruction, not a report. */
export function reportsFor(text: string): ReportKind[] {
  const q = text.toLowerCase()
  const out: ReportKind[] = []
  if (/cost|spend|budget|euro|€|geld|kosten|channel|kanal/.test(q)) out.push('costs')
  if (/behind|stuck|gap|missing|progress|hinter|shift|verschieb|region/.test(q)) out.push('behind')
  if (/need from me|decision|decide|waiting|offen|entscheid|from me|approve/.test(q)) out.push('need')
  return out
}

export function costsThisWeek(opts: {
  activities: Activity[]
  missions: Mission[]
  channels: Channel[]
  since: number
  region?: string
}): Report {
  const byAgent = new Map<string, number>()
  for (const a of opts.activities) {
    if (a.at < opts.since || !a.cost_eur) continue
    byAgent.set(a.agent, (byAgent.get(a.agent) ?? 0) + a.cost_eur)
  }
  const byRegion = new Map<string, number>()
  for (const m of opts.missions) {
    if (m.at < opts.since || !m.cost_eur) continue
    const name = m.region || 'Unspecified'
    byRegion.set(name, (byRegion.get(name) ?? 0) + m.cost_eur)
  }
  const focus = opts.region?.toLowerCase()
  const channels = opts.channels
    .filter((c) => c.cost_eur > 0)
    .sort((a, b) => (focus && a.region.toLowerCase() === focus ? 0 : 1) - (focus && b.region.toLowerCase() === focus ? 0 : 1) || b.cost_eur - a.cost_eur)
    .slice(0, 5)
  const total = [...byAgent.values()].reduce((s, n) => s + n, 0)
  const lines: ReportLine[] = [{ label: 'Spent since Monday', value: money(total) }]
  for (const [key, value] of [...byAgent.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6))
    lines.push({ group: 'By agent', label: agentName(key), value: money(value) })
  for (const [name, value] of [...byRegion.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6))
    lines.push({ group: 'By region', label: name, value: money(value) })
  for (const c of channels)
    lines.push({ group: 'By channel', label: c.name, value: `${money(c.cost_eur)}${c.region ? `, ${c.region}` : ''}` })
  const note = total === 0 && channels.length === 0
    ? 'Nothing has been booked since Monday. Channel lines appear when a plan has a price; those are planned costs, not spend.'
    : 'Agent lines are spend since Monday. Region lines are mission cost over the same days, so a euro can appear in both. Channel lines are the planned price, not spend.'
  return { title: 'Costs this week', lines, note }
}

export function whereBehind(o: Overview | null, health: Health | null, focus?: string | null): Report {
  if (!o) return { title: 'Where we are behind', lines: [], note: 'The numbers are not loaded yet.' }
  const focusKey = focus?.toLowerCase()
  const behind = o.regions
    .filter((r) => r.missing > 0 || (r.required > 0 && r.progress < 1))
    .sort((a, b) => {
      if (focusKey) {
        const af = a.region.toLowerCase() === focusKey ? 0 : 1
        const bf = b.region.toLowerCase() === focusKey ? 0 : 1
        if (af !== bf) return af - bf
      }
      return b.missing - a.missing || a.progress - b.progress
    })
  const lines: ReportLine[] = behind.slice(0, 6).map((r) => ({
    label: r.region,
    value: r.missing > 0 ? `${r.missing} of ${r.required} still open, ${Math.round(r.progress * 100)}%` : `${Math.round(r.progress * 100)}% filled`,
  }))
  for (const item of (health?.items ?? []).filter((i) => i.urgent).slice(0, 3))
    lines.push({ group: 'Urgent', label: item.short || item.question, value: item.deadline ? `by ${item.deadline}` : 'needs you' })
  return {
    title: 'Where we are behind',
    lines,
    note: behind.length === 0 ? 'No region is short of people right now.' : focus ? `Asked about ${focus}. Other gaps follow.` : undefined,
  }
}

export function needFromYou(decisions: Decision[], health: Health | null): Report {
  const open = decisions.filter((d) => d.chosen === null)
  const lines: ReportLine[] = open.slice(0, 6).map((d) => ({
    label: d.question,
    value: d.asked_by || 'open',
    href: `#organization/decisions/${d.id}`,
  }))
  for (const item of (health?.items ?? []).filter((i) => i.type === 'mandate').slice(0, 3))
    lines.push({ group: 'Mandates', label: item.short || item.question, value: 'proposed', href: '#organization/decisions' })
  return {
    title: 'What I need from you',
    lines,
    note: lines.length === 0 ? 'Nothing is waiting on you.' : undefined,
  }
}

export function speak(report: Report): string {
  if (!report.lines.length) return report.note ?? 'Nothing to add.'
  const shown = report.lines.slice(0, 3).map((l) => `${l.label}: ${l.value}`)
  return `${report.title}. ${shown.join('. ')}.${report.note ? ` ${report.note}` : ''}`
}
