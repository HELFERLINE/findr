import { useEffect, useState } from 'react'
import { useItems, type Decision } from '../../api'
import { CANDIDATES, COUNTRIES, type Stage, useWorld } from '../../data/europe'

/** The way to a hire. Whoever is further along has passed the steps before. */
export const STEPS = ['found', 'invited', 'interviewed', 'hired'] as const
export type Way = Record<(typeof STEPS)[number], number>
export type Place = {
  name: string; country: string; example: boolean; missing: number; needed: number; way: Way
  /** Day the people are needed, empty when unknown. */
  by: string; role: string; asks: Decision[]
  /** Example places only: what is done on the way to opening. */
  milestones: { name: string; date: string; done: boolean }[]; planned: boolean
}
type Row = { need_id: string; region: string; role: string; start: string; needed: number; hired: number; open: number }

const ALIAS: Record<string, string> = { wien: 'vienna', münchen: 'munich', zürich: 'zurich', köln: 'cologne', prag: 'prague', genf: 'geneva', rom: 'rome', mailand: 'milan', warschau: 'warsaw' }
export const keyOf = (name: string) => { const k = name.trim().toLowerCase(); return ALIAS[k] ?? k }

const REACHED: Record<Stage, number> = { sourced: 1, screening: 2, interview: 3, offer: 3, hired: 4, rejected: 0 }
const way = (reached: number[]): Way => Object.fromEntries(STEPS.map((s, i) => [s, reached.filter((r) => r > i).length])) as Way

function examples(): Place[] {
  return COUNTRIES.flatMap((c) => c.markets.filter((m) => !m.live?.includes('open_roles')).map((m) => {
    const people = CANDIDATES.filter((x) => x.country === c.code && x.market === m.city)
    const open = m.milestones.find((x) => x.name === 'Go-live')
    return {
      name: m.city, country: c.name, example: true, missing: m.open_roles, needed: m.open_roles + m.hired, way: way(people.map((x) => REACHED[x.stage])),
      by: open?.date ?? '', role: '', asks: [], milestones: m.milestones.filter((x) => x.name !== 'First 10 people hired' || !x.done || m.hired >= 10), planned: m.status !== 'evaluating' && m.status !== 'not_planned',
    }
  }))
}

/** Every place: those with a real need (numbers as on Forecast), those with only a budget or a plan, and the example cities. Null until loaded. */
export function usePlaces(): Place[] | null {
  const [rows, setRows] = useState<Row[] | null>(null)
  const needs = useItems('needs'), people = useItems('candidates'), decisions = useItems('decisions')
  useWorld()
  const budgets = useItems('budgets'), plans = useItems('plans')
  useEffect(() => {
    let stale = false
    fetch('/api/auswertung/bedarf').then((r) => r.json()).then((x) => stale || setRows(x)).catch(() => stale || setRows((old) => old ?? []))
    return () => { stale = true }
  }, [needs, people, decisions])
  if (!rows) return null

  const seeds = examples()
  const countryOf = (name: string) => seeds.find((s) => keyOf(s.name) === keyOf(name))?.country ?? ''
  const real = new Map<string, Place>()
  // The server seeds needs for example markets; only a need somebody asked for has a plan behind it.
  const asked = new Set(plans.map((x) => keyOf(x.region)))
  for (const r of rows) {
    const k = keyOf(r.region)
    const mine = people.filter((c) => c.need_id === r.need_id && c.stage !== 'rejected')
    const steps = way(mine.map((c) => STEPS.indexOf(c.stage as keyof Way) + 1))
    const ids = new Set(people.filter((c) => c.need_id === r.need_id).map((c) => c.id))
    const asks = decisions.filter((d) => d.chosen === null && (d.need_id === r.need_id || (d.candidate_id && ids.has(d.candidate_id))))
    const old = real.get(k)
    const sum = old ? Object.fromEntries(STEPS.map((s) => [s, old.way[s] + steps[s]])) as Way : steps
    real.set(k, {
      name: r.region, country: countryOf(r.region), example: !asked.has(k), missing: r.open + (old?.missing ?? 0), needed: r.needed + (old?.needed ?? 0), way: sum,
      by: [old?.missing ? old.by : '', r.open || !old ? r.start : ''].filter(Boolean).sort()[0] ?? '', role: r.role, asks: [...(old?.asks ?? []), ...asks], milestones: [], planned: true,
    })
  }
  const kept = seeds.filter((s) => !real.has(keyOf(s.name)))
  const taken = new Set([...real.keys(), ...kept.filter((s) => s.missing > 0).map((s) => keyOf(s.name))])
  for (const region of [...budgets, ...plans].map((x) => x.region).filter(Boolean)) {
    if (taken.has(keyOf(region))) continue
    taken.add(keyOf(region))
    real.set(keyOf(region), { name: region, country: countryOf(region), example: false, missing: 0, needed: 0, way: way([]), by: '', role: '', asks: [], milestones: [], planned: false })
  }
  return [...real.values(), ...kept.filter((s) => !real.has(keyOf(s.name)))]
}

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
export const isDue = (p: Place) => !p.by || p.by <= iso(new Date())
/** Due first, then by day, then by how many are missing. */
export const byUrgency = (a: Place, b: Place) =>
  (isDue(a) ? '' : a.by).localeCompare(isDue(b) ? '' : b.by) || b.missing - a.missing
