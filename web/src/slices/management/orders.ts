import { useEffect, useState } from 'react'

/** Demo customer orders of a food-delivery platform, from /api/management/orders (server/slices/management_orders.py). */
export type OrderStatus = 'open' | 'on_way' | 'late' | 'delivered'
/** id, region index, status index, drop-off lat/lon, pickup lat/lon, progress 0–1 on the way, minutes waited, rating 1–5 (0 = none), kitchen index */
export type OrderRow = [string, number, number, number, number, number, number, number, number, number, number]
export type Recruiting = {
  level: 'up' | 'more' | 'steady'; riders: number; text: string; why: string; target_min: number
  need?: { id: string; role: string; required: number; missing: number; start: string }
  candidates?: { found: number; invited: number; interviewed: number; hired: number }
  missions?: { agent: string; goal: string; status: string }[]
}
export type Coming = {
  kind: 'partners' | 'launch' | 'weather' | 'weekend' | 'event'; why: string; start: string; days: number; length_days: number | null
  change_pct: number; orders_per_day_now: number; orders_per_day_then: number; shifts: number; riders: number; found: number
  source: 'forecast' | 'demo'; trend: string; text: string
}
export type OrderRegion = {
  name: string; country: string; ll: [number, number]; spread_km: number
  open: number; waiting: number; on_way: number; late: number; delivered_hour: number
  avg_wait_min: number; promised_min: number; load: number; satisfaction: number | null; unhappy_share: number
  recruiting: Recruiting; kitchens: string[]; forecast: Coming | null
}
export type Orders = {
  at: number; speed: number; status: OrderStatus[]; fields: string[]
  regions: OrderRegion[]; orders: OrderRow[]; totals: { open: number; late: number; riders_wanted: number }
}

/** Polls the demo while the layer is on: the world moves (new orders, deliveries) even when nothing else changes. */
export function useOrders(on: boolean, every = 4000): Orders | null {
  const [data, setData] = useState<Orders | null>(null)
  useEffect(() => {
    if (!on) return
    let stop = false
    const load = () => fetch('/api/management/orders').then((r) => (r.ok ? r.json() : null)).then((d) => { if (!stop && d) setData(d) }).catch(() => {})
    load()
    const t = setInterval(load, every)
    return () => { stop = true; clearInterval(t) }
  }, [on, every])
  return data
}

/** 0 = fine (lime) … 1 = bad (red), as a hue for the dark map. */
export const hue = (bad: number) => Math.round(95 * (1 - Math.min(1, Math.max(0, bad))))
/** How bad a wait is: at 60 % of the promised time all fine, at the promised time red. */
export const waitBad = (r: OrderRegion) => (r.avg_wait_min / r.promised_min - 0.6) / 0.4
/** How bad satisfaction is: 4.6 stars fine, 3.4 red. */
export const satBad = (s: number | null) => (s === null ? 0 : (4.6 - s) / 1.2)
export const day = (iso: string) => { const [, m, d] = iso.split('-'); return `${d}.${m}.` }
