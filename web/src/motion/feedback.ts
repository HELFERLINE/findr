import { still } from './still'
import { toast } from './toast'

/** Decision feedback. One layer for every place that answers a decision, no per-view code:
 * it watches the PATCH that sets `chosen` on /api/decisions/<id> and the button that was pressed.
 * Pressed option shows a spinner, the others dim. Saved: the card folds away and a toast says what was chosen and
 * what happens now, with Undo where the server allows it. Error: the card shakes and says why.
 * On the kiosk the card itself turns into "Decided: <choice>" first: there it is read from across the room.
 * Counters that change bump, and the feed line the decision causes pulses. */

const CARD = '.en-ask, .kiosk__waiting, .hx-panel, li, section, article'
const HOLD_MS = 1700
const WINDOW_MS = 8000
let pressed: { el: HTMLElement; at: number } | null = null
let lastDecision = 0

addEventListener('click', (e) => {
  const el = (e.target as Element | null)?.closest?.<HTMLElement>('button, [role=button], a')
  if (el) pressed = { el, at: performance.now() }
}, true)

/** The button that made this decision: the one just clicked, or the numbered option for a key press. */
function pressedFor(chosen: number): HTMLElement | null {
  if (pressed && performance.now() - pressed.at < 1500 && pressed.el.isConnected) return pressed.el
  return document.querySelectorAll<HTMLElement>('.en-ask .en-opts .opt')[chosen] ?? null
}

const text = (el: Element | null | undefined) => el?.querySelector('.opt__name')?.textContent?.replace(/^\d/, '').trim() || el?.textContent?.trim().slice(0, 60) || ''

type Option = { label?: string; detail?: string }
type Saved = { id?: string; kind?: string; options?: Option[] } | null

/** One short line on what happens now: by kind, or the option's own detail where that is short enough to read in passing. */
function nextLine(d: Saved, chosen: number) {
  const detail = d?.options?.[chosen]?.detail ?? ''
  if (d?.kind === 'hire') return chosen === 0 ? 'Onboarding comes next' : 'The agents keep looking'
  if (d?.kind === 'budget') return 'The agents start searching'
  return detail.length <= 44 ? detail.replace(/\.$/, '') : ''
}

/** Offers Undo on the toast if the server can take this answer back. */
async function offerUndo(id: string, add: ReturnType<typeof toast>) {
  const rows: { decision_id: string; undone_at: number | null; final: string }[] = await native('/api/entscheiden/verlauf').then((r) => (r.ok ? r.json() : []))
  const row = rows.find((x) => x.decision_id === id && x.undone_at === null)
  if (!row || row.final) return
  add('Undo', async () => {
    const r = await native(`/api/entscheiden/rueckgaengig/${id}`, { method: 'POST' })
    const body = await r.json().catch(() => ({}))
    if (r.ok) toast('Undone', body.stays || 'The question is open again')
    else toast('Not undone', String(body.detail ?? `server said ${r.status}`), 'critical')
  })
}

function check() {
  const ns = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(ns, 'svg')
  svg.setAttribute('viewBox', '0 0 24 24')
  svg.setAttribute('class', 'fb-check')
  svg.setAttribute('aria-hidden', 'true')
  const c = document.createElementNS(ns, 'circle')
  c.setAttribute('cx', '12'); c.setAttribute('cy', '12'); c.setAttribute('r', '10')
  const p = document.createElementNS(ns, 'path')
  p.setAttribute('d', 'M7 12.5l3.2 3.2L17 9')
  svg.append(c, p)
  return svg
}

/** Lay "Decided" over a card; fold it away if it is a leftover copy, otherwise fade back to the live card. */
function morph(card: HTMLElement, label: string, next: string, fold: boolean) {
  card.classList.add('fb-card')
  if (getComputedStyle(card).position === 'static') card.style.position = 'relative'
  card.querySelector(':scope > .fb-done')?.remove()
  const done = document.createElement('div')
  done.className = 'fb-done'
  done.setAttribute('role', 'status')
  const title = document.createElement('b')
  title.textContent = `Decided: ${label}`
  const line = document.createElement('span')
  line.textContent = next
  const words = document.createElement('div')
  words.append(title, line)
  done.append(check(), words)
  card.append(done)
  if (!fold) done.onclick = () => unveil(done)  // never in the way: a click shows the card underneath
  setTimeout(() => (fold ? collapse(card) : unveil(done)), HOLD_MS)
}

function unveil(done: HTMLElement) {
  done.classList.add('fb-done--out')
  setTimeout(() => done.remove(), still() ? 0 : 260)
}

function collapse(el: HTMLElement) {
  if (still()) return el.remove()
  el.style.height = `${el.offsetHeight}px`
  el.getBoundingClientRect()
  el.classList.add('fb-fold')
  el.addEventListener('transitionend', (e) => { if (e.propertyName === 'height') el.remove() })
  setTimeout(() => el.remove(), 600)
}

/** A copy of the card where it was, for when the view drops the real one at once. */
function ghostOf(card: HTMLElement) {
  const ghost = card.cloneNode(true) as HTMLElement
  ghost.classList.add('fb-ghost')
  ghost.setAttribute('aria-hidden', 'true')
  ghost.querySelectorAll('.m-ink, .fb-err').forEach((n) => n.remove())
  ghost.querySelectorAll<HTMLButtonElement>('button').forEach((b) => { b.disabled = true; b.tabIndex = -1 })
  return ghost
}

function begin(chosen: number) {
  lastDecision = performance.now()
  const btn = pressedFor(chosen)
  const loud = !!btn?.closest('.kiosk')
  const card = btn?.closest<HTMLElement>(CARD) ?? null
  const others = card ? [...card.querySelectorAll<HTMLButtonElement>('button')].filter((b) => b !== btn) : []
  const was = new Map<HTMLElement, boolean>()
  const lock = (b: HTMLElement, state: string) => {
    was.set(b, (b as HTMLButtonElement).disabled)
    b.dataset.fb = state
    if (b instanceof HTMLButtonElement) b.disabled = true
  }
  if (btn) {
    lock(btn, 'busy')
    btn.setAttribute('aria-busy', 'true')
    const spin = document.createElement('span')
    spin.className = 'hx-spinner fb-spin'
    btn.append(spin)
  }
  others.forEach((b) => lock(b, 'dim'))
  card?.querySelector(':scope > .fb-err')?.remove()
  const release = () => {
    was.forEach((off, b) => { delete b.dataset.fb; if (b instanceof HTMLButtonElement) b.disabled = off })
    btn?.removeAttribute('aria-busy')
    btn?.querySelector('.fb-spin')?.remove()
  }

  // If the view swaps the card for the next one, the answer sits on top of the new card for a moment.
  // If it just drops it, a copy stays in its place, carries the answer and folds away.
  const settle = (el: HTMLElement, label: string, next: string, fold: boolean) => (loud ? morph(el, label, next, fold) : fold && collapse(el))
  let ghost: HTMLElement | null = null
  let saved: [string, string] | null = null
  let ghostFold = true
  const parent = card?.parentElement
  const after = card?.nextSibling ?? null
  const twin = (n: Node): n is HTMLElement => n instanceof HTMLElement && n.tagName === card!.tagName && n.classList[0] === card!.classList[0]
  const watcher = card && parent ? new MutationObserver((records) => {
    if (card.isConnected || ghost) return
    watcher!.disconnect()
    if (!parent.isConnected) return
    const swapped = records.flatMap((r) => [...r.addedNodes]).find(twin)
    let fold = true
    if (swapped) { ghost = swapped; fold = false } else {
      ghost = ghostOf(card)
      parent.insertBefore(ghost, after && after.parentNode === parent ? after : null)
    }
    if (saved) settle(ghost, ...saved, fold)
    else ghostFold = fold
  }) : null
  watcher?.observe(parent!, { childList: true })
  setTimeout(() => watcher?.disconnect(), 4000)

  return {
    done(d: Saved) {
      const label = d?.options?.[chosen]?.label ?? text(btn)
      const next = nextLine(d, chosen)
      saved = [label, next]
      const add = toast(label || 'Saved', next)
      if (d?.id) offerUndo(d.id, add).catch(() => {})
      if (ghost) return settle(ghost, label, next, ghostFold)
      // Views that keep the card (it only changes) get the answer on top of it, then the live card again.
      setTimeout(() => {
        if (ghost || !card) return
        release()
        if (card.isConnected) { watcher?.disconnect(); settle(card, label, next, false) }
      }, 320)
    },
    fail(why: string) {
      watcher?.disconnect()
      release()
      if (!card?.isConnected) return void toast('Not saved', why, 'critical')
      card.classList.remove('fb-shake')
      void card.offsetWidth
      card.classList.add('fb-shake')
      setTimeout(() => card.classList.remove('fb-shake'), 500)
      const err = document.createElement('p')
      err.className = 'fb-err'
      err.setAttribute('role', 'alert')
      err.textContent = `Not saved: ${why}`
      card.append(err)
      setTimeout(() => err.remove(), 8000)
    },
  }
}

const native = window.fetch.bind(window)
window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
  const method = (init?.method ?? (input instanceof Request ? input.method : 'GET')).toUpperCase()
  let chosen: unknown = null
  if (method === 'PATCH' && /\/api\/decisions\/[^/?#]+$/.test(url.split('?')[0]) && typeof init?.body === 'string') {
    try { chosen = JSON.parse(init.body).chosen } catch { /* not ours */ }
  }
  if (typeof chosen !== 'number') return native(input, init)
  const fb = begin(chosen)
  try {
    const r = await native(input, init)
    if (!r.ok) {
      const why = await r.clone().text().then((t) => { try { return JSON.parse(t).detail ?? t } catch { return t } }).catch(() => '')
      fb.fail(String(why || `server said ${r.status}`).slice(0, 140))
    } else {
      r.clone().json().then((d) => fb.done(d), () => fb.done(null))
    }
    return r
  } catch (e) {
    fb.fail(e instanceof TypeError ? 'server not reachable' : String(e).slice(0, 140))
    throw e
  }
}

/* Consequences: counters bump when their number changes, a counter that drops to nothing shrinks away,
 * and the feed line a decision causes slides in with a short pulse. */
const COUNT = '.hx-count, .hx-badge, .mg-meta'
const FEED = '.kiosk__feed li, .vl-line, .en-list li'

function flash(el: Element, cls: string) {
  el.classList.remove(cls)
  void (el as HTMLElement).offsetWidth
  el.classList.add(cls)
  setTimeout(() => el.classList.remove(cls), 1200)
}

new MutationObserver((list) => {
  const recent = performance.now() - lastDecision < WINDOW_MS
  const bumped = new Set<Element>()
  let fed = false
  for (const m of list) {
    const at = m.target instanceof Element ? m.target : m.target.parentElement
    if (!at || at.closest('.fb-ghost, .fb-toasts')) continue
    const count = at.closest(COUNT)
    if (count && !bumped.has(count) && /\d/.test(count.textContent ?? '')) { bumped.add(count); flash(count, 'fb-bump') }
    if (!recent) continue
    m.removedNodes.forEach((n) => {
      if (!(n instanceof HTMLElement) || !n.matches('.hx-count') || !at.isConnected) return
      const gone = n.cloneNode(true) as HTMLElement
      gone.textContent = '0'
      gone.classList.add('fb-gone')
      gone.setAttribute('aria-hidden', 'true')
      at.insertBefore(gone, m.nextSibling && m.nextSibling.parentNode === at ? m.nextSibling : null)
      setTimeout(() => gone.remove(), still() ? 0 : 700)
    })
    if (fed) continue
    const added = [...m.addedNodes].find((n): n is Element => n instanceof Element && n.matches(FEED))
    const item = added ?? (m.type === 'characterData' || m.type === 'childList' ? at.closest(FEED) : null)
    if (item && item === item.parentElement?.firstElementChild) { fed = true; flash(item, 'fb-new') }
  }
}).observe(document.body, { subtree: true, childList: true, characterData: true })
