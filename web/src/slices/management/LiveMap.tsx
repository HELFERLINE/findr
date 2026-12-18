import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { Maximize2, Minus, Plus } from 'lucide-react'
import * as maplibregl from 'maplibre-gl'
import 'maplibre-gl/dist/maplibre-gl.css'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?url'
import { useItems, type Activity, type Candidate } from '../../api'
import { useDark } from '../../theme'
import { Parts } from '../../ui'
import { eur, pct, useLive, type Overview, type Place } from './data'
import { baseStyle, LAND } from './mapStyle'

// Orte, die die Agents nennen, mit Koordinaten. Field Force ist lokal: die Karte zoomt auf das, was gerade passiert.
export const PLACES: Record<string, [number, number]> = {
  Singapore: [1.3521, 103.8198], Sydney: [-33.8688, 151.2093], Dubai: [25.2048, 55.2708], London: [51.5074, -0.1278], Amsterdam: [52.3676, 4.9041], Milan: [45.4642, 9.19], Paris: [48.8566, 2.3522],
  Gleisdorf: [47.1047, 15.7083], Weiz: [47.2189, 15.6253], Leibnitz: [46.7826, 15.5389],
  Leoben: [47.3765, 15.0914], Kapfenberg: [47.444, 15.293], 'Bruck an der Mur': [47.41, 15.27], Hartberg: [47.2806, 15.97],
  Feldbach: [46.955, 15.888], Fürstenfeld: [47.05, 16.08], Voitsberg: [47.0436, 15.1606], Deutschlandsberg: [46.8159, 15.2153],
  Frohnleiten: [47.27, 15.32], Kalsdorf: [46.965, 15.48], Wildon: [46.883, 15.51],
  Vienna: [48.2082, 16.3738], Wien: [48.2082, 16.3738], 'St. Pölten': [48.2047, 15.6256], 'Wiener Neustadt': [47.8151, 16.2464], Krems: [48.41, 15.6],
  Linz: [48.3069, 14.2858], Wels: [48.157, 14.0289], Steyr: [48.0427, 14.4213], Salzburg: [47.8095, 13.055],
  Innsbruck: [47.2692, 11.4041], Bregenz: [47.5031, 9.7471], Dornbirn: [47.4125, 9.7417], Klagenfurt: [46.6249, 14.305],
  Villach: [46.6111, 13.8558], Waldviertel: [48.6, 15.2], Zwettl: [48.6, 15.17], Eisenstadt: [47.8456, 16.5233], Munich: [48.137, 11.575], München: [48.137, 11.575], Berlin: [52.52, 13.405], Zurich: [47.3769, 8.5417], Zürich: [47.3769, 8.5417],
}
// Corners for `start="europe"`: from Iberia and the Baltics to Singapore.
const EUROPE: [number, number][] = [[-8, -10], [60, 125]]
const names = Object.keys(PLACES).sort((a, b) => b.length - a.length)
export const find = (text: string) => names.find((n) => text.toLowerCase().includes(n.toLowerCase()))

export const AGENTS: Record<string, { name: string; tone: string; verb: string }> = {
  suche: { name: 'Sourcing', tone: 'violet', verb: 'searching' },
  gespraech: { name: 'Interview', tone: 'teal', verb: 'talking' },
  auswertung: { name: 'Forecast', tone: 'info', verb: 'calculating' },
  management: { name: 'Chief Agent', tone: 'warning', verb: 'briefing' },
}
const STAGE_TONE: Record<Candidate['stage'], string> = { found: 'violet', invited: 'info', interviewed: 'teal', hired: 'ok', rejected: '' }

// Vite moves MapLibre's files, so its worker cannot find itself next to the main file: point it at the bundled copy.
maplibregl.setWorkerUrl(workerUrl)

const hash = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) | 0, 7)
const jitter = (id: string, [lat, lon]: [number, number], km = 4): [number, number] => {
  const h = hash(id), a = ((h & 1023) / 1023) * 2 * Math.PI, d = (((h >> 10) & 1023) / 1023) * km
  return [lat + (d / 111) * Math.sin(a), lon + (d / 76) * Math.cos(a)]
}
const ago = (at: number) => {
  const s = Math.max(0, Math.round(Date.now() / 1000 - at))
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : new Date(at * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

type Spot = { id: string; at: number; ll: [number, number]; agent: string; text: string; place: string }

/** Wo welcher Agent gerade was tut: Kandidaten als Punkte, jede neue Aktivität poppt an ihrem Ort auf. */
/** `overlay` draws extra markers (e.g. the regional offices) and gets the zoom to draw them smaller far out; `extra` are points the view must include.
 * Opt-in for an explorable map (defaults keep the Kiosk as it is): `scrollZoom` lets the wheel zoom (`'cooperative'`: only with ctrl/⌘ or a pinch,
 * so the page still scrolls), `controls` adds +/- and an overview button and frames offices, regions and people with room for the pins.
 * `roam` (the full-size Map tab) is both at once, with plain wheel and keyboard zoom.
 * Once the viewer pans or zooms, the frame stops following new points until Overview is pressed. */
export default function LiveMap({ height = 420, big = false, dark = false, roam = false, overlay, extra = [], scrollZoom: wheel = false, controls: ctl = false, onMap, only = false, start, refit, fitMaxZoom }: {
  height?: number | string; big?: boolean; dark?: boolean; roam?: boolean
  overlay?: (at: (ll: [number, number]) => { left: number; top: number }, zoom: number) => ReactNode; extra?: [number, number][]
  scrollZoom?: boolean | 'cooperative'; controls?: boolean
  /** Opt-in: hands out the MapLibre map, e.g. for a layer that moves the camera (customer orders). */
  onMap?: (m: maplibregl.Map | null) => void
  /** Opt-in: frame only the `extra` points, not home and the funnel places (e.g. Expansion on another continent). */
  only?: boolean
  /** Opt-in: `'europe'` starts on Europe (the roll-out) instead of the home region, and Overview frames Europe again. */
  start?: 'europe'
  /** Opt-in: a new value flies to the frame again even after the viewer panned (e.g. Expansion when a country is picked). */
  refit?: string
  /** Opt-in: the closest the frame may zoom in (default 10, `big` 11). */
  fitMaxZoom?: number
}) {
  const scrollZoom = roam || wheel, controls = roam || ctl
  const people = useItems('candidates')
  const activities = useItems('activities')
  const needs = useItems('needs')
  const o = useLive<Overview>('overview')
  const box = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(800)
  const [h, setH] = useState(400)
  const [, tick] = useState(0)
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    const ro = new ResizeObserver(() => { setW(el.clientWidth); setH(el.clientHeight) })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  useEffect(() => { const t = setInterval(() => tick((n) => n + 1), 2000); return () => clearInterval(t) }, [])
  // Base map: MapLibre with OpenFreeMap vector tiles. Our overlays stay HTML on top and follow every frame of a pan or zoom.
  const mapBox = useRef<HTMLDivElement>(null)
  const [map, setMap] = useState<maplibregl.Map | null>(null)
  const night = useDark()
  useEffect(() => {
    if (!mapBox.current) return
    const m = new maplibregl.Map({
      container: mapBox.current, style: { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': night ? LAND.dark : LAND.light } }] },
      center: start === 'europe' ? [55, 32] : [103.82, 1.35], zoom: start === 'europe' ? 2 : 9, minZoom: 1.5, maxZoom: 15, attributionControl: false, renderWorldCopies: false,
      dragRotate: false, pitchWithRotate: false, scrollZoom: !!scrollZoom, cooperativeGestures: scrollZoom === 'cooperative',
      keyboard: roam, fadeDuration: 150,
    })
    m.touchZoomRotate.disableRotation()
    m.addControl(new maplibregl.AttributionControl({ compact: false }), 'bottom-right')
    // The OpenFreeMap sprite lacks a few icons the style names (wood pattern, village dot): draw nothing for those.
    m.setMissingStyleImageResolver((id) => { if (!m.hasImage(id)) m.addImage(id, { width: 1, height: 1, data: new Uint8Array(4) }) })
    let raf = 0
    const follow = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; tick((n) => n + 1) }) }
    m.on('move', follow)
    // Once someone pans or zooms by hand, new data no longer pulls the view back; the overview button hands it back.
    const mine = (e: { originalEvent?: Event }) => { if (e.originalEvent) auto.current = false }
    m.on('dragstart', mine)
    m.on('zoomstart', mine)
    setMap(m)
    return () => { cancelAnimationFrame(raf); m.remove(); setMap(null) }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!map) return
    let on = true
    baseStyle(night).then((st) => on && map.setStyle(st, { diff: false })).catch((e) => console.warn('base map style:', e))
    return () => { on = false }
  }, [map, night])
  useEffect(() => { onMap?.(map) }, [map]) // eslint-disable-line react-hooks/exhaustive-deps
  const [open, setOpen] = useState<{ place: string; pinned: boolean } | null>(null)

  const home = find(needs[0]?.region ?? '') ?? 'Singapore'
  const spots: Spot[] = useMemo(() => {
    const byName = (t: string) => people.find((p) => t.includes(p.name))
    return activities.slice(-60).map((a: Activity) => {
      const who = byName(a.text)
      const place = find(a.text) ?? (who && find(who.region)) ?? home
      return { id: a.id, at: a.at, ll: jitter(a.id, PLACES[place], 1.5), agent: a.agent, text: a.text, place }
    })
  }, [activities, people, home])
  const places: (Place & { ll: [number, number] })[] = (o?.places ?? [])
    .map((p) => ({ ...p, ll: PLACES[find(p.place) ?? ''] }))
    .filter((p) => p.ll && (p.found || p.contacted))

  // View: every place with a funnel plus recent activity and the `extra` points, kept inside the middle ~62% of the map.
  const points: [number, number][] = only && extra.length ? [...extra] : [...(places.length ? places.map((p) => p.ll) : spots.slice(-15).map((s) => s.ll)), PLACES[home], ...extra]
  if (start === 'europe') points.push(...EUROPE)
  const lats = points.map((p) => p[0]), lons = points.map((p) => p[1])
  const view = [Math.min(...lons), Math.min(...lats), Math.max(...lons), Math.max(...lats)].map((v) => v.toFixed(3)).join(',') + `|${w}x${h}`
  // With controls the overview is everything: also every candidate, and pixel padding that leaves room for the office pins above their point.
  if (controls) points.push(...spots.slice(-15).map((s) => s.ll), ...people.map((p) => jitter(p.id, PLACES[find(p.region) ?? home])))
  const first = useRef(true)
  const auto = useRef(true)
  const fit = (duration: number) => {
    if (!map) return
    const [x1, y1, x2, y2] = view.split('|')[0].split(',').map(Number)
    const padding = controls
      ? { top: Math.min(150, h * 0.3), bottom: Math.min(110, h * 0.2), left: Math.min(170, w * 0.22), right: Math.min(170, w * 0.22) }
      : { top: h * 0.19, bottom: h * 0.19, left: w * 0.19, right: w * 0.19 }
    map.fitBounds([[x1, y1], [x2, y2]], { padding, maxZoom: fitMaxZoom ?? (big ? 11 : 10), duration, essential: true })
  }
  useEffect(() => {
    if (!map) return
    map.resize()
    if (first.current || auto.current) fit(first.current ? 0 : 1400)
    first.current = false
  }, [map, view]) // eslint-disable-line react-hooks/exhaustive-deps
  const refitted = useRef(refit)
  useEffect(() => {
    if (!map || refitted.current === refit) return
    refitted.current = refit
    auto.current = true
    fit(1200)
  }, [map, refit]) // eslint-disable-line react-hooks/exhaustive-deps
  const zoom = map?.getZoom() ?? 9
  // Far out (Europe) the halos shrink with the map and the HTML marks get smaller (`live--far`), so nothing piles up.
  const far = zoom < 6.5
  const shrink = Math.min(1, Math.max(0.2, (zoom - 3) / 5))
  const at = (ll: [number, number]) => {
    if (!map) return { left: -9999, top: -9999 }
    const p = map.project([ll[1], ll[0]])
    return { left: p.x, top: p.y }
  }

  const now = Date.now() / 1000
  const maxFound = Math.max(1, ...places.map((p) => p.found + p.contacted))
  // Big screens show the funnel cards right away; the small map shows names, and a card on hover or click.
  const cards = big ? places.slice(0, 7) : places.filter((p) => p.place === open?.place)
  // Place names: biggest first, a name that would touch another name or an office pin (drawn above its point) is left out.
  type Box = [number, number, number, number]
  const hit = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]
  const taken: Box[] = extra.map((ll) => { const q = at(ll); return [q.left - 95, q.top - 90, q.left + 95, q.top + 4] })
  const towns = places.filter((p) => !cards.includes(p)).toSorted((a, b) => b.found - a.found).filter((p) => {
    const q = at(p.ll), half = (`${p.place}  ${p.found}`.length * 6.4 + 14) / 2
    const b: Box = [q.left - half - 4, q.top + 6, q.left + half + 4, q.top + 32]
    if (b[0] < 0 || b[2] > w || b[1] < 30 || b[3] > h - 34 || taken.some((t) => hit(t, b))) return false
    taken.push(b)
    return true
  })
  const placed: { left: number; top: number }[] = []
  const fresh = Object.values(Object.fromEntries(spots.filter((s) => now - s.at < 12).map((s) => [s.agent, s])))

  return (
    <div className={`live${big ? ' live--big' : ''}${dark && night ? ' live--dark' : ''}${far ? ' live--far' : ''}`} ref={box} style={{ height }}>
      <div className="live__map" ref={mapBox} />
      {places.map((p) => {
        const r = (10 + 46 * Math.sqrt((p.found + p.contacted) / maxFound)) * shrink
        return <span key={`h${p.place}`} className="live__halo" style={{ ...at(p.ll), width: r * 2, height: r * 2, marginLeft: -r, marginTop: -r }} />
      })}
      {people.map((p) => (
        <span key={p.id} className="live__dot" data-tone={STAGE_TONE[p.stage]} style={at(jitter(p.id, PLACES[find(p.region) ?? home]))} title={`${p.name}, ${p.role} (${p.region})`} />
      ))}
      {spots.filter((s) => now - s.at < 60).map((s) => <span key={s.id} className="live__pulse" data-tone={AGENTS[s.agent]?.tone} style={at(s.ll)} />)}
      {towns.map((p) => (
        <button key={p.place} className="live__town" data-click={!big || undefined} style={at(p.ll)} disabled={big}
          onMouseEnter={() => !open?.pinned && setOpen({ place: p.place, pinned: false })}
          onClick={() => setOpen({ place: p.place, pinned: true })}><Parts of={[p.place, <b>{p.found}</b>]} /></button>
      ))}
      {cards.map((p) => {
        const pos = at(p.ll)
        let dy = 0
        while (placed.some((q) => Math.abs(q.left - pos.left) < 220 && Math.abs(q.top - (pos.top + dy)) < 112)) dy += 116
        placed.push({ left: pos.left, top: pos.top + dy })
        return (
          <Funnel key={p.place} p={p} style={{ ...pos, marginTop: dy }}
            onLeave={big ? undefined : () => !open?.pinned && setOpen(null)} onClose={big ? undefined : () => setOpen(null)} />
        )
      })}
      {big
        ? fresh.map((s) => (
          <div key={s.id} className="live__toast" data-tone={AGENTS[s.agent]?.tone} style={at(s.ll)}>
            <b>{AGENTS[s.agent]?.name ?? s.agent}</b> {s.text}<small>{ago(s.at)}</small>
          </div>
        ))
        : fresh.length > 0 && (
          // Small map: the latest news runs as one line along the top edge instead of on top of the places.
          <div className="live__feed">
            {fresh.toSorted((a, b) => b.at - a.at).slice(0, 1).map((s) => (
              <div key={s.id} className="live__toast" data-tone={AGENTS[s.agent]?.tone}>
                <b>{AGENTS[s.agent]?.name ?? s.agent}</b> <span>{s.text}</span><small><Parts of={[s.place, ago(s.at)]} /></small>
              </div>
            ))}
          </div>
        )}
      {overlay?.(at, zoom)}
      {controls && (
        <div className="live__zoom" role="group" aria-label="Map zoom">
          <button type="button" className="hx-btn hx-btn--sm hx-btn--icon live__zoom-in" data-key="+" title="Zoom in" aria-label="Zoom in"
            onClick={() => { auto.current = false; map?.zoomIn() }}><Plus size={16} /></button>
          <button type="button" className="hx-btn hx-btn--sm hx-btn--icon live__zoom-out" data-key="-" title="Zoom out" aria-label="Zoom out"
            onClick={() => { auto.current = false; map?.zoomOut() }}><Minus size={16} /></button>
          <button type="button" className="hx-btn hx-btn--sm live__fit" data-key="0" title="Frame all offices, regions and agents again"
            onClick={() => { auto.current = true; fit(900) }}><Maximize2 size={14} />Overview</button>
        </div>
      )}
      <div className="live__legend">
        {Object.values(AGENTS).map((a) => <span key={a.name}><i data-tone={a.tone} />{a.name}</span>)}
        <span><i className="live__legend-halo" />Profiles found</span>
      </div>
    </div>
  )
}

/** One place: found → contacted → replied → hired, what it cost, and the text test running there. */
function Funnel({ p, style, onLeave, onClose }: { p: Place; style: React.CSSProperties; onLeave?: () => void; onClose?: () => void }) {
  const steps: [string, number][] = [['Found', p.found], ['Contacted', p.contacted], ['Replied', p.replied], ['Hired', p.hired]]
  const t = p.test
  const base = Math.max(1, p.found, p.contacted)
  const rate = (v: { sent: number; replies: number }) => (v.sent ? v.replies / v.sent : 0)
  const lead = t ? t.variants.reduce((b, v, i) => (rate(v) > rate(t.variants[b]) ? i : b), 0) : 0
  return (
    <div className="funnel" style={style} onMouseLeave={onLeave} onClick={onClose} data-click={onClose ? true : undefined}>
      <div className="funnel__head"><b>{p.place}</b><span><Parts of={[`${p.found} profiles`, eur(p.cost_eur)]} /></span></div>
      <div className="funnel__steps">
        {steps.map(([label, v], i) => (
          <div key={label} className="funnel__step">
            <span className="funnel__bar"><i style={{ width: `${Math.max(v ? 4 : 0, (100 * v) / base)}%` }} data-step={i} /></span>
            <span className="funnel__num">{v}</span><span className="funnel__label">{label}</span>
          </div>
        ))}
      </div>
      {t && (
        <div className="funnel__test" data-won={t.winner !== null || undefined}>
          {t.winner !== null
            ? <>Winner <b>{t.variants[t.winner].label}</b> {pct(rate(t.variants[t.winner]))}</>
            : <>A/B round {t.round} {t.variants.map((v, i) => <span key={v.label} data-lead={i === lead && v.sent > 0 || undefined}>{v.label} {v.sent ? pct(rate(v)) : '–'}</span>)}</>}
        </div>
      )}
    </div>
  )
}
