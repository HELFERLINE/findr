import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { X } from 'lucide-react'
import type * as maplibregl from 'maplibre-gl'
import { Parts } from '../../ui'
import { day, hue, satBad, useOrders, waitBad, type OrderRegion, type Orders, type OrderStatus } from './orders'
import './orders.css'

export type OrdersMode = 'off' | 'now' | 'forecast'
type At = (ll: [number, number]) => { left: number; top: number }

const STATUS_NAME: Record<OrderStatus, string> = { open: 'Waiting for a rider', on_way: 'On the way', late: 'Late', delivered: 'Delivered' }
// Camera moves count as the viewer's own (LiveMap then stops re-framing its offices until Overview is pressed).
const own = { originalEvent: new Event('orders') }
const ORDER: OrderStatus[] = ['late', 'open', 'on_way', 'delivered']

/**
 * Optional layer for LiveMap: customer orders now (dots, clusters, wait tint, satisfaction, recruiting response)
 * and the forecast of what is coming. Plug in with `onMap` and `overlay`; off by default, LiveMap stays unchanged.
 */
export function useOrdersLayer() {
  const [mode, setMode] = useState<OrdersMode>('off')
  const data = useOrders(mode !== 'off')
  const [map, setMap] = useState<maplibregl.Map | null>(null)
  const before = useRef<{ center: maplibregl.LngLatLike; zoom: number } | null>(null)
  const fitted = useRef(false)

  // Switching on zooms out to every region with orders; switching off goes back to where the map was.
  const all = useCallback((d: Orders) => {
    if (!map) return
    const lats = d.regions.map((r) => r.ll[0]), lons = d.regions.map((r) => r.ll[1])
    const { clientWidth: w, clientHeight: h } = map.getContainer()
    map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], {
      padding: { top: h * 0.12, bottom: h * 0.16, left: w * 0.08, right: w * 0.08 }, duration: 1100, essential: true,
    }, own)
  }, [map])
  useEffect(() => {
    if (!map) return
    if (mode === 'off') {
      fitted.current = false
      if (before.current) map.easeTo({ ...before.current, duration: 900 }, own)
      before.current = null
      return
    }
    if (!before.current) before.current = { center: map.getCenter(), zoom: map.getZoom() }
    if (data && !fitted.current) { fitted.current = true; all(data) }
  }, [map, mode, data, all])
  const focus = useCallback((r: OrderRegion) => {
    if (!map) return
    const km = r.spread_km * 1.6, lat = r.ll[0]
    const dLat = km / 111, dLon = km / (111 * Math.cos((lat * Math.PI) / 180))
    map.fitBounds([[r.ll[1] - dLon, lat - dLat], [r.ll[1] + dLon, lat + dLat]], { padding: 40, maxZoom: 12.5, duration: 1200, essential: true }, own)
  }, [map])

  const overlay = (at: At): ReactNode => (
    <OrdersOverlay key="orders" at={at} mode={mode} setMode={setMode} data={data} map={map} focus={focus} overview={() => data && all(data)} />
  )
  return { mode, setMode, data, onMap: setMap, overlay }
}

function OrdersOverlay({ at, mode, setMode, data, map, focus, overview }: {
  at: At; mode: OrdersMode; setMode: (m: OrdersMode) => void; data: Orders | null; map: maplibregl.Map | null
  focus: (r: OrderRegion) => void; overview: () => void
}) {
  const [pinned, setPinned] = useState<string | null>(null)
  const [hover, setHover] = useState<string | null>(null)
  const on = mode !== 'off' && data
  const w = map?.getContainer().clientWidth ?? 800, h = map?.getContainer().clientHeight ?? 400

  const control = (
    <div className="ord-ctl" onMouseDown={(e) => e.stopPropagation()}>
      <span className="ord-ctl__label">Customer orders</span>
      {(['off', 'now', 'forecast'] as OrdersMode[]).map((m) => (
        <button key={m} className="hx-chip ord-ctl__chip" aria-pressed={mode === m} onClick={() => { setMode(m); setPinned(null) }}>
          {m === 'off' ? 'Off' : m === 'now' ? 'Now' : 'Forecast'}
        </button>
      ))}
      {on && <button className="hx-chip ord-ctl__chip" onClick={() => { setPinned(null); overview() }} title="Show every region with orders">All regions</button>}
    </div>
  )
  if (!on) return <>{control}{mode !== 'off' && <div className="ord-total">Loading orders…</div>}</>

  // Scale of the map right now: pixels per km at the first region. Decides dots vs. clusters and pills vs. cards.
  const r0 = data.regions[0].ll
  const a = at(r0), b = at([r0[0], r0[1] + 0.1])
  const pxKm = Math.hypot(b.left - a.left, b.top - a.top) / (0.1 * 111 * Math.cos((r0[0] * Math.PI) / 180))
  const city = pxKm >= 2.2
  const forecast = mode === 'forecast'

  // Orders: riders on the way sit between restaurant and door; clustered on a screen grid so Europe stays readable.
  // Europe: one bubble per region; city: a 16 px grid; close in: every order on its own.
  const cell = city ? (pxKm > 9 ? 0 : 16) : -1
  type Cluster = { x: number; y: number; n: number; by: Record<OrderStatus, number>; id: string; title: string }
  const grid = new Map<string, Cluster>()
  for (const o of data.orders) {
    const st = data.status[o[2]]
    const t = st === 'on_way' ? o[7] : 1
    const ll: [number, number] = st === 'on_way' ? [o[5] + (o[3] - o[5]) * t, o[6] + (o[4] - o[6]) * t] : [o[3], o[4]]
    const p = at(ll)
    if (p.left < -30 || p.top < -30 || p.left > w + 30 || p.top > h + 30) continue
    const key = cell < 0 ? `r${o[1]}` : cell ? `${Math.floor(p.left / cell)}:${Math.floor(p.top / cell)}` : o[0]
    let c = grid.get(key)
    if (!c) {
      const reg = data.regions[o[1]]
      c = { x: 0, y: 0, n: 0, by: { open: 0, on_way: 0, late: 0, delivered: 0 }, id: o[0],
        title: `${reg.kitchens[o[10]]}, ${reg.name}, ${STATUS_NAME[st]}, ${o[8]} min${o[9] ? `, ${o[9]}★` : ''}` }
      grid.set(key, c)
    }
    c.x += p.left; c.y += p.top; c.n += 1; c.by[st] += 1
  }
  const clusters = [...grid.values()]

  const regions = data.regions.map((r) => ({ r, p: at(r.ll), px: Math.max(city ? 40 : 30, r.spread_km * 1.5 * pxKm) }))
  const inView = regions.filter(({ p }) => p.left > 0 && p.top > 0 && p.left < w && p.top < h)
  // Cards: the pinned or hovered region; zoomed into a city also the busiest region in view.
  const show = new Set([pinned, hover].filter(Boolean) as string[])
  if (forecast && !show.size) {
    // The forecast the Forecast agent made itself first, then the soonest rise.
    const next = inView.filter(({ r }) => r.forecast)
      .toSorted((x, y) => Number(y.r.forecast!.source === 'forecast') - Number(x.r.forecast!.source === 'forecast') || x.r.forecast!.days - y.r.forecast!.days)[0]
    if (next) show.add(next.r.name)
  }
  if (city && !show.size) inView.toSorted((x, y) => y.r.open - x.r.open).slice(0, 1).forEach(({ r }) => show.add(r.name))

  type Box = [number, number, number, number]
  const hit = (a: Box, t: Box) => a[0] < t[2] && t[0] < a[2] && a[1] < t[3] && t[1] < a[3]
  // A card opens on the side of its point that covers fewer other regions, and the pills under it step aside.
  const CW = 310, CH = 230, GAP = 22
  const cards = inView.filter(({ r }) => show.has(r.name)).map(({ r, p }) => {
    const top = Math.max(70 + CH / 2, Math.min(p.top, h - CH / 2 - 10))
    const sides = [p.left + GAP, p.left - GAP - CW].map((left) => {
      const x = Math.max(4, Math.min(left, w - CW - 4))
      const box: Box = [x, top - CH / 2, x + CW, top + CH / 2]
      const covered = inView.filter((o) => o.r !== r && o.p.left > box[0] && o.p.left < box[2] && o.p.top > box[1] - 40 && o.p.top < box[3]).length
      const self = p.left > box[0] && p.left < box[2] ? 1 : 0
      return { box, score: covered + 2 * self }
    }).toSorted((a, b) => a.score - b.score)
    return { r, box: sides[0].box }
  })
  // Pills: busiest first, one that would touch another or a card is left out (its cluster still shows).
  const taken: Box[] = cards.map((c) => c.box)
  const pills = inView.filter(({ r }) => !forecast || r.forecast).toSorted((x, y) => y.r.open - x.r.open).filter(({ r, p }) => {
    if (show.has(r.name)) return false
    // About 7 px per mono character plus padding and the dot, measured from the label the pill will show.
    const chars = r.name.length + (forecast ? 30 : 18 + String(r.open).length)
    const half = chars * 3.6 + 12
    const bx: Box = [p.left - half - 4, p.top + 12, p.left + half + 4, p.top + 38]
    if (taken.some((t) => hit(bx, t))) return false
    taken.push(bx)
    return true
  })

  return (
    <>
      {!forecast && regions.map(({ r, p, px }) => (
        <span key={`t${r.name}`} className="ord-tint" style={{ ...p, width: px * 2, height: px * 2, marginLeft: -px, marginTop: -px, ['--h' as string]: hue(waitBad(r)) }} />
      ))}
      {forecast && regions.filter(({ r }) => r.forecast).map(({ r, p, px }) => (
        <span key={`f${r.name}`} className="ord-soon" style={{ ...p, width: px * 2.3, height: px * 2.3, marginLeft: -px * 1.15, marginTop: -px * 1.15 }} />
      ))}
      <div className={`ord-dots${forecast ? ' ord-dots--dim' : ''}`}>
        {clusters.map((c) => {
          const x = c.x / c.n, y = c.y / c.n
          if (c.n === 1) {
            const st = ORDER.find((s) => c.by[s])!
            return <span key={c.id} className="ord-dot" data-status={st} style={{ left: x, top: y }} title={c.title} />
          }
          const size = Math.min(city ? 34 : 46, 9 + Math.sqrt(c.n) * (city ? 2.4 : 2.9))
          let acc = 0
          const stops = ORDER.filter((s) => c.by[s]).map((s) => { const from = acc; acc += (100 * c.by[s]) / c.n; return `var(--ord-${s}) ${from}% ${acc}%` })
          return (
            <span key={c.id} className="ord-cluster" style={{ left: x, top: y, width: size, height: size, marginLeft: -size / 2, marginTop: -size / 2, background: `conic-gradient(${stops.join(',')})` }}
              title={`${c.n} orders, ${ORDER.filter((s) => c.by[s]).map((s) => `${c.by[s]} ${STATUS_NAME[s].toLowerCase()}`).join(', ')}`}>
              {size >= 20 && <b>{c.n}</b>}
            </span>
          )
        })}
      </div>
      {pills.map(({ r, p }) => (
        <button key={`p${r.name}`} className="ord-pill" data-soon={(forecast && !!r.forecast) || undefined} style={p}
          onMouseEnter={() => !pinned && setHover(r.name)} onMouseLeave={() => setHover(null)}
          onClick={() => { setPinned(r.name); setHover(null); focus(r) }}>
          {forecast && r.forecast
            ? <><b>{r.name}</b> <Parts of={['coming soon', `from ${day(r.forecast.start)}`, `+${r.forecast.change_pct}%`]} /></>
            : <><i style={{ ['--h' as string]: hue(satBad(r.satisfaction)) }} /><b>{r.name}</b> <Parts of={[`${r.open} open`, `${Math.round(r.avg_wait_min)} min`]} />{r.recruiting.riders > 0 && <em data-level={r.recruiting.level}>+{r.recruiting.riders}</em>}</>}
        </button>
      ))}
      {cards.map(({ r, box }) => (
        <Card key={`c${r.name}`} r={r} forecast={forecast} style={{ left: box[0], top: (box[1] + box[3]) / 2, transform: 'translate(0,-50%)' }}
          pinned={pinned === r.name} onClose={() => setPinned(null)} onLeave={() => setHover(null)} />
      ))}
      <div className="ord-total" data-forecast={forecast || undefined}>
        {forecast
          ? <><b>Forecast</b> <Parts of={['expected orders, not real yet', `${data.regions.filter((r) => r.forecast).length} regions rise soon`, `${data.regions.reduce((n, r) => n + (r.forecast?.riders ?? 0), 0)} riders wanted ahead`]} /></>
          : <><b>Now</b> <Parts of={[`${data.totals.open.toLocaleString('en')} orders open`, <span className="ord-total__late">{data.totals.late} late</span>, `${data.totals.riders_wanted} riders wanted`]} /></>}
      </div>
      {control}
      <div className="ord-legend">
        {forecast
          ? <span><i className="ord-legend__soon" />Coming soon (forecast)</span>
          : <>
            {ORDER.map((s) => <span key={s}><i data-status={s} />{STATUS_NAME[s]}</span>)}
            <span><i className="ord-legend__heat" />Wait: on time → long</span>
          </>}
      </div>
    </>
  )
}

function Stars({ s }: { s: number | null }) {
  if (s === null) return <span className="hx-ink-2">no ratings yet</span>
  return <span className="ord-stars" style={{ ['--h' as string]: hue(satBad(s)) }}><i />{s.toFixed(1)}★</span>
}

/** One region: what customers see now, how recruiting reacts, and what the forecast says is coming. */
function Card({ r, forecast, style, pinned, onClose, onLeave }: {
  r: OrderRegion; forecast: boolean; style: React.CSSProperties; pinned: boolean; onClose: () => void; onLeave: () => void
}) {
  const rec = r.recruiting, f = r.forecast
  const pipeline = rec.candidates
    ? `${rec.candidates.found} found, ${rec.candidates.invited} invited, ${rec.candidates.interviewed} interviewed${rec.candidates.hired ? `, ${rec.candidates.hired} hired` : ''}`
    : null
  return (
    <div className="ord-card" style={style} onMouseLeave={onLeave} data-forecast={forecast || undefined}>
      <header className="ord-card__head">
        <b>{r.name}</b><span>{forecast ? 'forecast' : 'customer orders now'}</span>
        {pinned && <button className="hx-btn hx-btn--ghost hx-btn--icon hx-btn--sm ord-card__x" onClick={onClose} aria-label="Close"><X size={16} /></button>}
      </header>
      {forecast ? (
        f ? <>
          <p className="ord-card__soon">Coming soon, in {f.days} day{f.days === 1 ? '' : 's'}</p>
          <p className="ord-card__why">{f.why}{f.trend && <><br /><small>{f.trend}</small></>}</p>
          <dl className="ord-card__kv">
            <dt>Orders a day</dt><dd>{f.orders_per_day_now.toLocaleString('en')} → <b>{f.orders_per_day_then.toLocaleString('en')}</b> (+{f.change_pct}%)</dd>
          </dl>
          <p className="ord-card__rec" data-level="up">{f.text}</p>
          <p className="ord-card__src">{f.source === 'forecast' ? 'From the Forecast agent and the need for this region' : 'Demo forecast'}</p>
        </> : <p className="hx-ink-2">No rise expected in the next weeks.</p>
      ) : <>
        <dl className="ord-card__kv">
          <dt>Open orders</dt><dd><Parts of={[<b>{r.open}</b>, `${r.waiting} waiting for a rider`, `${r.on_way} on the way`, <span className="ord-total__late">{r.late} late</span>]} /></dd>
          <dt>Avg. wait</dt><dd><span className="ord-heat" style={{ ['--h' as string]: hue(waitBad(r)) }} /><b>{Math.round(r.avg_wait_min)} min</b>, promised {r.promised_min}</dd>
          <dt>Customers</dt><dd><Stars s={r.satisfaction} />{r.unhappy_share > 0 && <>, {Math.round(100 * r.unhappy_share)}% unhappy</>}</dd>
          <dt>Delivered</dt><dd>{r.delivered_hour} in the last hour</dd>
        </dl>
        <p className="ord-card__rec" data-level={rec.level}>{rec.text}<small>{rec.why}</small></p>
        {(rec.need || pipeline) && (
          <p className="ord-card__link">
            {rec.need && <>Need {rec.need.role}: {rec.need.missing} missing of {rec.need.required}<br /></>}
            {pipeline && <>Sourcing agent: {pipeline}</>}
          </p>
        )}
        {f && <p className="ord-card__next">Forecast: from {day(f.start)} +{f.change_pct}% orders, recruiting already started</p>}
      </>}
    </div>
  )
}
