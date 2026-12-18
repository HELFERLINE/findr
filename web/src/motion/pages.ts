import { flushSync } from 'react-dom'
import { still } from './still'

/** Page changes: a View Transition when the top-level page changes, a plain cut otherwise or without support.
 * App calls `swap(newHash, () => setHash(newHash))`; sub-tab changes inside a page are not wrapped. */
const top = (h: string) => h.replace(/^#\/?/, '').split(/[/?]/)[0]
let last = location.hash
export function swap(hash: string, apply: () => void) {
  const from = last
  last = hash
  const vt = (document as Document & { startViewTransition?: (cb: () => void) => unknown }).startViewTransition
  if (!vt || still() || top(hash) === top(from) || document.hidden) return apply()
  vt.call(document, () => flushSync(apply))
}

/** Liquid pill behind the active rail link: stretches toward the new tab, then snaps in (FLIP, transform only). */
let pill: HTMLSpanElement | null = null
let at: DOMRect | null = null
function place() {
  const nav = document.querySelector<HTMLElement>('.rail nav')
  const on = nav?.querySelector<HTMLElement>('a[aria-current]')
  if (!nav || !on) { pill?.remove(); pill = null; at = null; return }
  if (!pill || pill.parentElement !== nav) {
    pill?.remove()
    pill = document.createElement('span')
    pill.className = 'm-pill'
    pill.setAttribute('aria-hidden', 'true')
    nav.append(pill)
    at = null
  }
  const n = nav.getBoundingClientRect(), r = on.getBoundingClientRect()
  const to = new DOMRect(r.left - n.left + nav.scrollLeft, r.top - n.top + nav.scrollTop, r.width, r.height)
  const from = at
  at = to
  Object.assign(pill.style, { width: `${to.width}px`, height: `${to.height}px`, transform: `translate(${to.x}px,${to.y}px)` })
  if (!from || still() || (from.x === to.x && from.y === to.y)) return
  const dx = to.x - from.x, dy = to.y - from.y
  const sx = from.width / to.width, sy = from.height / to.height
  // Stretch along the travel axis at the midpoint, squeeze across it, like a drop pulled along
  const vert = Math.abs(dy) >= Math.abs(dx)
  const s = 1 + Math.min(Math.abs(vert ? dy / to.height : dx / to.width), 3) * 0.35
  const mid = `translate(${from.x + dx * 0.55}px,${from.y + dy * 0.55}px) scale(${vert ? 0.94 : s},${vert ? s : 0.9})`
  pill.animate([
    { transform: `translate(${from.x}px,${from.y}px) scale(${sx},${sy})` },
    { transform: mid, offset: 0.35 },
    { transform: `translate(${to.x}px,${to.y}px) scale(1,1)` },
  ], { duration: 560, easing: 'linear(0, 0.06 4%, 0.5 18%, 0.9 32%, 1.04 42%, 1.06 48%, 1.02 60%, 0.995 75%, 1)' })
}
let queued = 0
const soon = () => { cancelAnimationFrame(queued); queued = requestAnimationFrame(place) }
new MutationObserver(soon).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ['aria-current'] })
addEventListener('resize', soon)
soon()
