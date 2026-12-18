import { still } from './still'

/** Entrances: a new page's blocks rise in one after another, and key figures count up the first time they show.
 * Watches the DOM, so no view needs code. Office tab and maps are left alone. */
const QUIET = '[class^="bo-"], [class*=" bo-"], [class^="ofm"], [class*=" ofm"], .maplibregl-map'
const PAGE = '.app > .rail + *'
const BLOCKS = ':scope > *, .hx-panel, .hx-table tbody tr, .kiosk__figures > *'
const FIGURES = '.kiosk__figures b, .aw-big, [data-count]'

let mountedAt = 0
let order = 0
function rise(el: HTMLElement) {
  if (el.classList.contains('m-enter') || el.closest(QUIET)) return
  const i = order++
  if (i > 8) return
  el.style.setProperty('--i', String(i))
  el.classList.add('m-enter')
  const done = (e: AnimationEvent) => {
    if (e.target !== el) return
    el.classList.remove('m-enter')
    el.style.removeProperty('--i')
    el.removeEventListener('animationend', done)
  }
  el.addEventListener('animationend', done)
}
function stagger(page: HTMLElement) {
  if (still() || page.matches(QUIET)) return
  mountedAt = performance.now()
  order = 0
  page.querySelectorAll<HTMLElement>(BLOCKS).forEach(rise)
}

const counted = new WeakSet<Text>()
function count(el: Element) {
  if (el.closest(QUIET)) return
  for (const node of el.childNodes) {
    if (node.nodeType !== Node.TEXT_NODE || counted.has(node as Text)) continue
    const text = node as Text
    counted.add(text)
    const m = /^(\D*?)(\d[\d,]*(?:\.\d+)?)(\D*)$/.exec(text.nodeValue ?? '')
    if (!m || still()) continue
    const [, pre, num, post] = m
    const goal = parseFloat(num.replace(/,/g, ''))
    if (!(goal > 1)) continue
    const decimals = num.split('.')[1]?.length ?? 0
    const fmt = (v: number) => pre + (num.includes(',') ? v.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals }) : v.toFixed(decimals)) + post
    const final = text.nodeValue!
    const t0 = performance.now(), dur = Math.min(450, 250 + goal * 2)
    let wrote = fmt(0)
    text.nodeValue = wrote
    const step = (now: number) => {
      if (text.nodeValue !== wrote) return // React wrote a new value; it wins
      const p = Math.min(1, (now - t0) / dur)
      const e = 1 - Math.pow(1 - p, 4)
      wrote = p < 1 ? fmt(decimals ? goal * e : Math.round(goal * e)) : final
      text.nodeValue = wrote
      if (p < 1) requestAnimationFrame(step)
    }
    requestAnimationFrame(step)
  }
}

function added(node: Node) {
  if (!(node instanceof HTMLElement)) return
  if (node.matches(PAGE)) stagger(node)
  else if (performance.now() - mountedAt < 1200 && node.matches('.hx-panel, .hx-table tbody tr')) {
    const page = node.closest<HTMLElement>(PAGE)
    if (page && !page.matches(QUIET)) rise(node)
  }
  if (node.matches(FIGURES)) count(node)
  node.querySelectorAll(FIGURES).forEach(count)
}
new MutationObserver((list) => { for (const r of list) r.addedNodes.forEach(added) })
  .observe(document.documentElement, { subtree: true, childList: true })
const first = () => {
  const page = document.querySelector<HTMLElement>(PAGE)
  if (page) stagger(page)
  document.querySelectorAll(FIGURES).forEach(count)
}
requestAnimationFrame(first)
