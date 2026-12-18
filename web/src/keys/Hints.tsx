import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { keyed, off, rows } from './registry'

const HOLD_MS = 400

type Hint = { key: string; x: number; y: number }

const scope = () => document.querySelector('dialog[open]') ?? document.querySelector('.app[inert]')

function find(): Hint[] {
  const above = scope()
  const out: Hint[] = []
  const put = (el: Element, key: string) => {
    const r = el.getBoundingClientRect()
    const x = Math.min(r.right + (el.closest('.rail nav') ? 12 : 0), innerWidth - 16), y = r.top + Math.min(r.height / 2, 24)
    if (r.width && y > 8 && y < innerHeight - 8 && r.left < innerWidth) out.push({ key, x, y })
  }
  if (above) return out
  keyed().forEach((el, key) => put(el, key))
  const all = rows(), at = all.indexOf(document.activeElement as HTMLElement)
  if (at < 0) { if (all[0]) put(all[0], 'j') } else {
    put(all[at], '⏎')
    if (all[at - 1]) put(all[at - 1], 'k')
    if (all[at + 1]) put(all[at + 1], 'j')
  }
  return out
}

/** Every control's key beside it, while Ctrl or Cmd is held alone. */
export default function Hints() {
  const [hints, setHints] = useState<Hint[] | null>(null)
  const layer = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let timer = 0
    const hide = () => { clearTimeout(timer); setHints(null) }
    const down = (e: KeyboardEvent) => {
      if (e.repeat) return
      hide()
      if ((e.key === 'Control' || e.key === 'Meta') && !off()) timer = window.setTimeout(() => setHints(find()), HOLD_MS)
    }
    const ends = ['keyup', 'pointerdown', 'wheel', 'blur'] as const
    addEventListener('keydown', down, true)
    ends.forEach((n) => addEventListener(n, hide, true))
    return () => {
      clearTimeout(timer)
      removeEventListener('keydown', down, true)
      ends.forEach((n) => removeEventListener(n, hide, true))
    }
  }, [])
  useLayoutEffect(() => { if (hints) layer.current?.showPopover() }, [hints])
  if (!hints?.length) return null
  return createPortal(
    <div ref={layer} popover="manual" className="keys-hints" aria-hidden="true">
      {hints.map((h) => <kbd key={h.key} style={{ left: h.x, top: h.y }}>{h.key}</kbd>)}
    </div>, document.body)
}
