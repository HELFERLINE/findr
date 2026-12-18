import { still } from './still'

/** Custom cursor: the system cursor stays; a small dot rides exactly on it and a light ring trails it.
 * Over buttons and rail links the ring snaps around the control, over other links it swells, over text fields,
 * the Office tab, maps, story and call page it steps aside. Fine pointers only, off with reduced motion.
 * Fast path: the dot is written straight from the pointer event, the ring from one rAF loop with time-based
 * smoothing; target rects are read once on enter (and once per scroll), never every frame. Transform only. */
const QUIET = '[class^="bo-"], [class*=" bo-"], [class^="ofm"], [class*=" ofm"], .maplibregl-map, .story, .call-app'
const WRAP = '.hx-btn, .rail a, .rail__dark, .hx-chip, [role=tab], .kiosk__talk'
const LINK = 'a[href], button, [role=button], summary, label[for], select, [tabindex]:not([tabindex="-1"])'
const TYPE = 'input:not([type=checkbox],[type=radio],[type=range],[type=button],[type=submit]), textarea, [contenteditable=""], [contenteditable=true]'
const fine = matchMedia('(hover: hover) and (pointer: fine)')
const BASE = 30 // ring size at rest
const FOLLOW = 45, SNAP = 32 // time constants in ms: ~98 % after 4τ (≈180 ms follow, ≈130 ms snap)

const root = document.documentElement
const dot = document.createElement('div')
const ring = document.createElement('div')
dot.className = 'm-cursor-dot'
ring.className = 'm-cursor-ring'
for (const el of [dot, ring]) el.setAttribute('aria-hidden', 'true')

let x = -100, y = -100 // pointer
let rx = -100, ry = -100, rw = BASE, rh = BASE // ring, visual
let boxW = BASE, boxH = BASE // ring element's layout size (changes only when the target changes)
let target: Element | null = null
let rect: DOMRect | null = null
let mode = ''
let raf = 0, last = 0, on = false

function setMode(m: string) {
  if (m === mode) return
  mode = m
  ring.dataset.mode = dot.dataset.mode = m
}
function resize(w: number, h: number, radius: number) {
  // Layout size changes once per target; the frame loop scales from the old visual size to it (FLIP)
  boxW = w; boxH = h
  ring.style.width = `${w}px`
  ring.style.height = `${h}px`
  ring.style.borderRadius = `${Math.min(radius, h / 2)}px`
}
function aim(el: Element | null) {
  const wrap = el && !el.closest(QUIET) && !el.closest(TYPE) ? el.closest(WRAP) : null
  if (wrap && !(wrap as HTMLButtonElement).disabled) {
    if (wrap !== target) {
      target = wrap
      rect = wrap.getBoundingClientRect()
      resize(rect.width + 8, rect.height + 8, parseFloat(getComputedStyle(wrap).borderTopLeftRadius) + 4)
    }
    setMode('wrap')
  } else {
    if (target) { target = null; rect = null; resize(BASE, BASE, 999) }
    setMode(!el || el.closest(QUIET) || el.closest(TYPE) ? 'off' : el.closest(LINK) ? 'link' : '')
  }
  kick()
}

function frame(now: number) {
  raf = 0
  const dt = Math.min(64, now - (last || now - 16))
  last = now
  let tx = x, ty = y, tw = BASE, th = BASE, tau = FOLLOW
  if (rect) {
    const cx = rect.left + rect.width / 2, cy = rect.top + rect.height / 2
    tx = cx + (x - cx) * 0.1; ty = cy + (y - cy) * 0.1
    tw = rect.width + 8; th = rect.height + 8; tau = SNAP
  } else if (mode === 'link') { tw = th = 48 }
  const k = 1 - Math.exp(-dt / tau)
  rx += (tx - rx) * k; ry += (ty - ry) * k
  const ks = 1 - Math.exp(-dt / SNAP)
  rw += (tw - rw) * ks; rh += (th - rh) * ks
  ring.style.transform = `translate3d(${rx - rw / 2}px,${ry - rh / 2}px,0) scale(${rw / boxW},${rh / boxH})`
  if (Math.abs(tx - rx) + Math.abs(ty - ry) + Math.abs(tw - rw) + Math.abs(th - rh) > 0.2) raf = requestAnimationFrame(frame)
  else last = 0
}
function kick() { if (!raf && on) raf = requestAnimationFrame(frame) }

function start() {
  if (on) return
  on = true
  document.body.append(ring, dot)
  root.classList.add('m-cursor')
}
function stop() {
  if (!on) return
  on = false
  dot.remove(); ring.remove()
  root.classList.remove('m-cursor')
}

function move(e: PointerEvent) {
  if (e.pointerType !== 'mouse') return
  if (!fine.matches || still()) return stop()
  const first = !on
  start()
  x = e.clientX; y = e.clientY
  dot.style.transform = `translate3d(${x}px,${y}px,0)`
  if (first) { rx = x; ry = y; aim(e.target as Element) }
  root.classList.remove('m-cursor-away')
  kick()
}
// pointerrawupdate arrives as soon as the OS reports movement, ahead of the frame's pointermove
const raw = 'onpointerrawupdate' in window
addEventListener(raw ? 'pointerrawupdate' as 'pointermove' : 'pointermove', move, { passive: true })
addEventListener('pointerover', (e) => { if (e.pointerType === 'mouse' && on) aim(e.target as Element) }, { passive: true })
let scrollQueued = false
addEventListener('scroll', () => {
  if (!target || scrollQueued) return
  scrollQueued = true
  requestAnimationFrame(() => { scrollQueued = false; if (target?.isConnected) { rect = target.getBoundingClientRect(); kick() } else aim(null) })
}, { passive: true, capture: true })
addEventListener('pointerdown', () => ring.classList.add('m-cursor-press'))
addEventListener('pointerup', () => ring.classList.remove('m-cursor-press'))
document.addEventListener('pointerleave', () => root.classList.add('m-cursor-away'))
addEventListener('blur', () => root.classList.add('m-cursor-away'))
fine.addEventListener('change', () => fine.matches || stop())
