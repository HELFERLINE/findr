import type { StyleSpecification, LayerSpecification } from 'maplibre-gl'

// Base map: OpenFreeMap vector tiles (no account, no key). By day its quiet light style as it is, in the dark its "dark" style recolored to the Agent 1on1 look:
// near-black land, deep green-black water, roads as faint toxic-green lines, labels in calm light grey.
const STYLE_URL = { light: 'https://tiles.openfreemap.org/styles/positron', dark: 'https://tiles.openfreemap.org/styles/dark' }
/** The land before the tiles are there. */
export const LAND = { light: '#f2f3f0', dark: '#0a0c0b' }

const C = {
  land: '#0a0c0b', landSoft: '#0e110f', wood: '#111611', water: '#0a1712', waterLine: '#123024',
  building: '#121512', minor: '#1a1f1b', majorCase: '#24301f', major: '#2c3a22',
  motorwayCase: 'rgba(198,255,0,.10)', motorway: 'rgba(198,255,0,.34)', motorwayFar: 'rgba(198,255,0,.16)', rail: '#1d231d',
  border: 'rgba(198,255,0,.28)', state: 'rgba(198,255,0,.14)',
  label: '#a7afa5', labelCity: '#dfe6dc', labelDim: '#6d766c', road: '#7d867b', halo: 'rgba(5,6,5,.92)',
}

type Paint = Record<string, unknown>
// Zoomed out (5-9, the Austria-wide Organization map; down to 2-4 for Europe) the map needs more contrast than close up (11+, the Kiosk):
// lighter land against dark water, clear green borders, visible cities. `far(lo, hi)` fades from one to the other.
const far = (lo: unknown, hi: unknown, from = 8, to = 11) => ['interpolate', ['linear'], ['zoom'], from, lo, to, hi]
const PAINT: [RegExp, Paint][] = [
  [/^background$/, { 'background-color': far('#172019', C.land) }],
  [/^water$/, { 'fill-color': far('#04100d', C.water) }],
  [/^waterway$/, { 'line-color': far('#1f5440', C.waterLine), 'line-width': ['interpolate', ['linear'], ['zoom'], 5, 0.6, 9, 1.2, 14, 2] }],
  [/^water_name$/, { 'text-color': '#4f8a6c', 'text-halo-color': C.halo, 'text-halo-width': 1 }],
  [/^landcover_(ice_shelf|glacier)$/, { 'fill-color': C.landSoft }],
  [/^landuse_residential$/, { 'fill-color': far('#222c20', C.landSoft, 6, 9), 'fill-opacity': far(0.9, 0.6, 6, 9) }],
  [/^landcover_wood$/, { 'fill-color': C.wood }],
  [/^landuse_park$/, { 'fill-color': C.wood }],
  [/^building$/, { 'fill-color': C.building, 'fill-outline-color': C.minor }],
  [/^aeroway-(taxiway|runway-casing)$/, { 'line-color': C.minor }],
  [/^highway_path$/, { 'line-color': C.minor }],
  [/^highway_minor$/, { 'line-color': C.minor }],
  [/^highway_major_casing$/, { 'line-color': C.majorCase }],
  [/^highway_major_inner$/, { 'line-color': C.major }],
  [/^highway_major_subtle$/, { 'line-color': '#34432a' }],
  [/^highway_motorway_casing$/, { 'line-color': far('rgba(0,0,0,0)', C.motorwayCase, 9, 10) }],
  [/^highway_motorway_inner$/, { 'line-color': far('rgba(255,214,0,.5)', C.motorway, 8, 10), 'line-width': ['interpolate', ['exponential', 1.4], ['zoom'], 6, 0.9, 9, 1.4, 20, 30] }],
  [/^highway_motorway_subtle$/, { 'line-color': C.motorwayFar }],
  [/^railway/, { 'line-color': C.rail }],
  [/^highway_name/, { 'text-color': C.road, 'text-halo-color': C.halo, 'text-halo-width': 1.2, 'text-halo-blur': 0 }],
  // Europe-wide (zoom 3-5) the many inner state lines would drown the country borders: they fade in from zoom 4 to 6.
  [/^boundary_state$/, { 'line-color': ['interpolate', ['linear'], ['zoom'], 4, 'rgba(198,255,0,.08)', 6, 'rgba(198,255,0,.38)', 8, 'rgba(198,255,0,.38)', 11, C.state], 'line-width': ['interpolate', ['linear'], ['zoom'], 5, 0.8, 9, 1.2, 14, 2] }],
  [/^boundary_country/, { 'line-color': far('rgba(198,255,0,.6)', C.border), 'line-width': ['interpolate', ['linear'], ['zoom'], 2, 0.8, 4, 1.2, 9, 2.2, 14, 3], 'line-blur': 0.3 }],
  [/^place_(city|city_large)$/, { 'text-color': C.labelCity, 'text-halo-color': C.halo, 'text-halo-width': 1.4, 'text-halo-blur': 0.5 }],
  [/^place_(town|village)$/, { 'text-color': C.label, 'text-halo-color': C.halo, 'text-halo-width': 1.3, 'text-halo-blur': 0.5 }],
  // State names only from zoom 5 on: Europe-wide they would bury the country names.
  [/^place_state$/, { 'text-color': '#8e998b', 'text-halo-color': C.halo, 'text-halo-width': 1.2, 'text-opacity': ['interpolate', ['linear'], ['zoom'], 4.5, 0, 5.5, 1] }],
  [/^place_(other|suburb)$/, { 'text-color': C.labelDim, 'text-halo-color': C.halo, 'text-halo-width': 1.2 }],
  [/^place_country/, { 'text-color': '#c6ff00', 'text-halo-color': C.halo, 'text-halo-width': 1.4 }],
]

const recolor = (l: LayerSpecification): LayerSpecification => {
  const paint = PAINT.find(([re]) => re.test(l.id))?.[1]
  return paint ? ({ ...l, paint: { ...(l as { paint?: Paint }).paint, ...paint } } as LayerSpecification) : l
}

const cached: Partial<Record<keyof typeof STYLE_URL, Promise<StyleSpecification>>> = {}
/** The style of a mode, fetched once per page. */
export function baseStyle(night: boolean): Promise<StyleSpecification> {
  const mode = night ? 'dark' : 'light'
  return (cached[mode] ??= fetch(STYLE_URL[mode])
    .then((r) => r.json() as Promise<StyleSpecification>)
    // The road shields' filters compare a null ref length, which MapLibre warns about on every load; we do not need them.
    .then((s) => ({ ...s, layers: s.layers.filter((l) => !l.id.startsWith('highway-shield')) }))
    .then((s) => (night ? { ...s, layers: s.layers.map(recolor) } : s))
    .catch((e) => { delete cached[mode]; throw e }))
}
