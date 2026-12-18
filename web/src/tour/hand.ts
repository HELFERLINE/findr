import { still } from '../motion/still'

/** The visible pointer of the demo, and what a hand does: look, glide, click, type, drag. Everything waits while the demo is paused and throws when it ends. */
const DEADLINE = 4000

export class Left extends Error {}
export type Gate = { open: () => Promise<void> }
export type Find = () => Element | null | undefined | false

let at = [innerWidth / 2, innerHeight / 2]
let arrow: HTMLElement | null = null

const put = (x: number, y: number) => { at = [x, y]; if (arrow) arrow.style.transform = `translate(${x}px,${y}px)` }
const frame = () => new Promise<number>(requestAnimationFrame)

export function show() {
  if (arrow) return
  arrow = document.createElement('div')
  arrow.className = 'tour-hand'
  arrow.setAttribute('aria-hidden', 'true')
  arrow.innerHTML = '<i></i><svg width="30" height="32" viewBox="0 0 26 28"><path d="M3 2v20l5.4-4.8 3.5 8 4-1.8-3.5-7.8h7.2z"/></svg>'
  document.body.append(arrow)
  put(at[0], at[1])
}
export const hide = () => { arrow?.remove(); arrow = null }

const visible = (el: Element) => el.checkVisibility({ visibilityProperty: true }) && !el.matches(':disabled')

export class Hand {
  private gate: Gate
  constructor(gate: Gate) { this.gate = gate }

  /** Seconds of demo time; they stand still while it is paused. */
  async rest(seconds: number) {
    let left = seconds * 1000
    while (left > 0) {
      await this.gate.open()
      const step = Math.min(left, 100)
      await new Promise((done) => setTimeout(done, step))
      left -= step
    }
    await this.gate.open()
  }

  /** The element as soon as it is on the page; nothing after the deadline. */
  async see(find: Find, ms = DEADLINE): Promise<HTMLElement | null> {
    await this.gate.open()
    const now = () => { const el = find(); return el && visible(el) ? (el as HTMLElement) : null }
    const found = now() ?? await new Promise<HTMLElement | null>((done) => {
      const end = (el: HTMLElement | null) => { watch.disconnect(); clearTimeout(late); done(el) }
      const watch = new MutationObserver(() => { const el = now(); if (el) end(el) })
      const late = setTimeout(() => end(now()), ms)
      watch.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['disabled', 'class', 'aria-current', 'aria-selected', 'data-state'] })
    })
    await this.gate.open()
    return found
  }

  /** Scrolls only when the element is not comfortably in view; `top` brings it to the top of the page. */
  async look(el: Element, top = false) {
    if (el.closest('.rail')) return el.scrollIntoView({ block: 'nearest' })
    const r = el.getBoundingClientRect(), room = innerHeight - 80
    if (!top && r.top > 60 && r.bottom < room) return
    const by = top || r.height > room - 60 ? r.top - 70 : (r.top + r.bottom - room) / 2
    scrollBy({ top: by, behavior: still() ? 'instant' : 'smooth' })
    for (let y = -1, same = 0; same < 6;) { await frame(); same = scrollY === y ? same + 1 : 0; y = scrollY }
    await this.gate.open()
  }

  async glide(x: number, y: number, step?: (x: number, y: number) => void, ms?: number) {
    const [x0, y0] = at
    const long = still() ? 0 : ms ?? Math.max(260, Math.min(800, Math.hypot(x - x0, y - y0) * 1.1))
    for (let began = performance.now(), k = 0; k < 1;) {
      const now = await frame()
      k = long ? Math.max(0, Math.min(1, (now - began) / long)) : 1
      const e = k * k * (3 - 2 * k)
      put(x0 + (x - x0) * e, y0 + (y - y0) * e)
      step?.(at[0], at[1])
    }
    await this.gate.open()
  }

  async point(el: Element, top = false) {
    await this.look(el, top)
    const r = el.getBoundingClientRect()
    await this.glide(r.left + Math.min(r.width / 2, 150), r.top + Math.min(r.height / 2, 60))
  }

  async click(el: HTMLElement) {
    await this.point(el)
    await this.rest(0.12)
    arrow?.setAttribute('data-down', '')
    await this.rest(0.12)
    arrow?.removeAttribute('data-down')
    el.click()
  }

  /** Types into a field React controls. */
  async type(el: HTMLInputElement, text: string) {
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    const write = (value: string) => { set.call(el, value); el.dispatchEvent(new Event('input', { bubbles: true })) }
    el.focus({ preventScroll: true })
    for (let n = still() ? text.length : 0; n <= text.length; n++) { write(text.slice(0, n)); await this.rest(0.028) }
    el.blur()
  }

  /** Drags a handle over the given distances, one after the other. A made-up pointer cannot be captured, so the handle is told it is. */
  async drag(el: HTMLElement, ways: number[]) {
    await this.point(el)
    const send = (type: string) => el.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, clientX: at[0], clientY: at[1], pointerId: 1, pointerType: 'touch' }))
    const had = { setPointerCapture: () => {}, hasPointerCapture: () => true, releasePointerCapture: () => {} }
    Object.assign(el, had)
    try {
      arrow?.setAttribute('data-down', '')
      send('pointerdown')
      for (const by of ways) { await this.glide(at[0], at[1] + by, () => send('pointermove'), 1100); await this.rest(0.7) }
      send('pointerup')
    } finally {
      arrow?.removeAttribute('data-down')
      for (const name of Object.keys(had)) delete (el as unknown as Record<string, unknown>)[name]
    }
  }
}
