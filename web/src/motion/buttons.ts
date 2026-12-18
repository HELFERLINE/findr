import { still } from './still'

/** One listener for the whole app: ink drop on press, magnetic pull on primary buttons. No per-view code. */
const PRESSABLE = '.hx-btn, .hx-chip, .rail a, .rail__dark, [role=tab], .kiosk__talk'
const QUIET = '[class^="bo-"], [class*=" bo-"], [class^="ofm"], [class*=" ofm"], .maplibregl-map'

function target(e: Event, sel: string) {
  const el = (e.target as Element | null)?.closest?.<HTMLElement>(sel)
  if (!el || el.parentElement?.closest(QUIET) || (el as HTMLButtonElement).disabled || still()) return null
  return el
}

function ink(e: PointerEvent) {
  if (e.button !== 0) return
  const el = target(e, PRESSABLE)
  if (!el) return
  if (getComputedStyle(el).position === 'static') el.style.position = 'relative'
  const r = el.getBoundingClientRect()
  const wrap = document.createElement('span')
  wrap.className = 'm-ink'
  const drop = document.createElement('i')
  const x = e.clientX - r.left, y = e.clientY - r.top
  const d = 2 * Math.hypot(Math.max(x, r.width - x), Math.max(y, r.height - y))
  drop.style.cssText = `--x:${x}px;--y:${y}px;--d:${d}px`
  wrap.append(drop)
  el.append(wrap)
  const release = () => {
    drop.classList.add('out')
    setTimeout(() => wrap.remove(), 520)
    removeEventListener('pointerup', release)
    removeEventListener('pointercancel', release)
  }
  addEventListener('pointerup', release)
  addEventListener('pointercancel', release)
}

let pulled: HTMLElement | null = null
function magnet(e: PointerEvent) {
  const el = e.pointerType === 'mouse' ? target(e, '.hx-btn--primary, .kiosk__talk') : null
  if (pulled && pulled !== el) { pulled.style.removeProperty('--mx'); pulled.style.removeProperty('--my') }
  pulled = el
  if (!el) return
  const r = el.getBoundingClientRect()
  const k = 0.18
  el.style.setProperty('--mx', `${((e.clientX - r.left - r.width / 2) * k).toFixed(1)}px`)
  el.style.setProperty('--my', `${((e.clientY - r.top - r.height / 2) * k * 1.4).toFixed(1)}px`)
}

addEventListener('pointerdown', ink, { passive: true })
addEventListener('pointermove', magnet, { passive: true })
