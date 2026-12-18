import { still } from './still'

/** Scroll motion: blocks below the fold rise in as they scroll into view (IntersectionObserver, once),
 * Office tab and maps stay still. */
const QUIET = '[class^="bo-"], [class*=" bo-"], [class^="ofm"], [class*=" ofm"], .maplibregl-map'
const PAGE = '.app > .rail + *'
const BLOCKS = '.hx-panel, .hx-table tbody tr, .page > section, .page > div'

const io = new IntersectionObserver((list) => {
  for (const e of list) {
    if (!e.isIntersecting) continue
    const el = e.target as HTMLElement
    io.unobserve(el)
    el.classList.add('m-in')
    el.addEventListener('transitionend', () => el.classList.remove('m-out', 'm-in'), { once: true })
    setTimeout(() => el.classList.remove('m-out', 'm-in'), 1200)
  }
}, { rootMargin: '0px 0px -8% 0px' })

function watch(el: HTMLElement) {
  if (still() || el.classList.contains('m-out') || el.closest(QUIET) || el.closest('.m-out')) return
  const r = el.getBoundingClientRect()
  if (r.top < innerHeight || r.height === 0) return // already on screen: the page entrance handles it
  el.classList.add('m-out')
  io.observe(el)
}
function scan(root: Element) {
  if (!root.closest(PAGE)) return
  if (root.matches(BLOCKS)) watch(root as HTMLElement)
  root.querySelectorAll<HTMLElement>(BLOCKS).forEach(watch)
}
new MutationObserver((list) => {
  for (const r of list) r.addedNodes.forEach((n) => n instanceof HTMLElement && requestAnimationFrame(() => n.isConnected && scan(n)))
}).observe(document.documentElement, { subtree: true, childList: true })
requestAnimationFrame(() => document.querySelector(PAGE) && scan(document.querySelector(PAGE)!))

