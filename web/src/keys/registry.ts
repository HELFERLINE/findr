import { useEffect, useRef } from 'react'

/*
 * The app's one key listener.
 * An element with `data-key="r"` is clicked by that key (a field gets the focus); `data-key="g 1"` is one key after the other.
 * Rows with `data-row` are walked with j and k. A key that needs more than a click is bound with `useKeys` and wins over the attribute.
 */

type Act = (() => unknown) | false | null | undefined
type Bound = { current: Record<string, Act>; always: boolean }

const CONTROL = 'a, button, input, textarea, select, summary, [role=button]'
const FIELD = 'input, textarea, select, [contenteditable]'
const CHORD_MS = 1500
const bound: Bound[] = []
let first = 0

export const typing = (e: Event) => !!(e.target as HTMLElement).closest?.(FIELD)

/** The candidate's own pages and the opening animation have no keys of ours. */
export const off = () => /^#\/(apply|call)/.test(location.hash) || !!document.querySelector('.findr-intro')
/** The large story has its own keys; the page under it must not answer. */
const covered = () => !!document.querySelector('.app[inert]')

export const controlOf = (el: Element) => (el.matches(CONTROL) ? el : el.querySelector(CONTROL)) as HTMLElement | null
const usable = (el: Element) => el.checkVisibility({ visibilityProperty: true }) && !controlOf(el)?.matches(':disabled')

/** Every control on screen with its key. Where two ask for the same key, the first has it. */
export function keyed() {
  const seen = new Map<string, HTMLElement>()
  for (const el of document.querySelectorAll<HTMLElement>('[data-key]')) {
    const key = el.dataset.key!
    if (key && !seen.has(key) && usable(el)) seen.set(key, el)
  }
  return seen
}

export const rows = () => [...document.querySelectorAll<HTMLElement>('[data-row]')].filter(usable)

export function use(el: Element) {
  const control = controlOf(el)
  if (!control) return
  if (control.matches(FIELD) && !control.matches('[type=checkbox], [type=radio]')) control.focus()
  else control.click()
}

function step(by: 1 | -1) {
  const all = rows()
  const at = all.indexOf(document.activeElement as HTMLElement)
  const next = all[at < 0 ? 0 : at + by]
  next?.focus()
  next?.scrollIntoView({ block: 'nearest' })
  return !!next
}

function run(key: string, anywhere: boolean) {
  for (const b of bound.toReversed()) {
    const act = (b.always || !anywhere) && b.current[key]
    if (act) { act(); return true }
  }
  if (anywhere) return false
  if (key === 'j' || key === 'k') return step(key === 'j' ? 1 : -1)
  const el = keyed().get(key === 'Escape' ? 'esc' : key)
  if (!el?.matches(CONTROL)) return false
  use(el)
  return true
}

/* Capture, and installed before any page: nothing on a page can take a key first. */
addEventListener('keydown', (e) => {
  if (e.repeat && e.key !== 'j' && e.key !== 'k') return
  if (off() || document.querySelector('dialog[open]')) return
  const mod = e.ctrlKey || e.metaKey
  const name = mod && (e.key === 'Enter' || e.key === 'k') && !e.altKey && !e.shiftKey ? `ctrl+${e.key}` : e.key
  if (name === e.key && (mod || e.altKey)) return
  if (typing(e) && name === e.key && name !== 'Escape') return
  const second = performance.now() - first < CHORD_MS
  first = !second && name === 'g' ? performance.now() : 0
  if (first) return
  if (!(second && run(`g ${name}`, covered())) && !run(name, covered())) return
  e.preventDefault()
  e.stopImmediatePropagation()
}, true)

/** Binds keys while the component is mounted; a falsy action leaves the key alone. `always`: also while the story covers the page. */
export function useKeys(keys: Record<string, Act>, always = false) {
  const own = useRef<Bound>({ current: keys, always })
  useEffect(() => { own.current.current = keys })
  useEffect(() => {
    const b = own.current
    bound.push(b)
    return () => { bound.splice(bound.indexOf(b), 1) }
  }, [])
}
