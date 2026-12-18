import { still } from './still'

/** Small toasts at the bottom. They stack and go by themselves; only their own buttons catch a click.
 * `toast(title, line?, tone?)` from anywhere; no React needed. The returned function adds a button, for one that is only known later. */
const LIFE_MS = 4500
const MAX = 3
let shelf: HTMLElement | null = null

function home() {
  if (shelf?.isConnected) return shelf
  shelf = document.createElement('div')
  shelf.className = 'fb-toasts'
  shelf.setAttribute('role', 'status')
  shelf.setAttribute('aria-live', 'polite')
  document.body.append(shelf)
  return shelf
}

const ICON = {
  ok: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11"/><path d="M7 12.5l3.2 3.2L17 9"/></svg>',
  critical: '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11"/><path d="M12 7v6M12 16.5v.5"/></svg>',
}

export function toast(title: string, line = '', tone: 'ok' | 'critical' = 'ok') {
  const box = home()
  const t = document.createElement('div')
  t.className = 'fb-toast'
  t.dataset.tone = tone
  t.innerHTML = ICON[tone]
  const words = document.createElement('div')
  const b = document.createElement('b')
  b.textContent = b.title = title
  words.append(b)
  if (line) { const s = document.createElement('span'); s.textContent = s.title = line; words.append(s) }
  const x = document.createElement('button')
  x.className = 'fb-toast__x'
  x.setAttribute('aria-label', 'Dismiss')
  x.textContent = '×'
  t.append(words, x)
  box.append(t)
  const go = () => {
    if (t.classList.contains('fb-toast--out')) return
    t.classList.add('fb-toast--out')
    setTimeout(() => t.remove(), still() ? 0 : 240)
  }
  x.onclick = go
  let timer = setTimeout(go, LIFE_MS)
  t.onpointerenter = () => clearTimeout(timer)
  t.onpointerleave = () => { timer = setTimeout(go, 1500) }
  const live = [...box.children].filter((c) => !c.classList.contains('fb-toast--out'))
  live.slice(0, Math.max(0, live.length - MAX)).forEach((c) => (c.querySelector('.fb-toast__x') as HTMLElement).click())
  return (label: string, act: () => void) => {
    const a = document.createElement('button')
    a.className = 'fb-toast__act'
    a.textContent = label
    a.onclick = () => { go(); act() }
    x.before(a)
  }
}
