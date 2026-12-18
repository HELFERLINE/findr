import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { useItems } from '../api'
import { controlOf, keyed, use, useKeys } from './registry'

export type Entry = { group: string; name: string; note?: string; key?: string; run: () => void; confirm?: { yes: string; no: string } }

/** Shown before anything is typed; the rest is found by typing. The first entry only ever opens a page, so Ctrl+K and Enter decide nothing. */
const FIRST = ['Decisions', 'On this page', 'Pages', 'Dashboard', 'Actions']
const MOST = 8

/** How well `text` fits: whole words before parts of words before letters in order. 0 is no match. */
function fit(query: string, text: string) {
  const q = query.toLowerCase().trim(), t = text.toLowerCase()
  if (!q) return 1
  if (t.startsWith(q)) return 100
  const words = q.split(/\s+/)
  if (words.every((w) => t.includes(w))) return 60 + words.filter((w) => new RegExp(`(^|\\W)${w.replace(/\W/g, '\\$&')}`).test(t)).length
  let at = -1, gaps = 0
  for (const c of q.replace(/\s/g, '')) {
    const next = t.indexOf(c, at + 1)
    if (next < 0) return 0
    if (at >= 0) gaps += next - at - 1
    at = next
  }
  return gaps <= q.length * 2 ? Math.max(1, 30 - gaps) : 0
}

const words = (el: HTMLElement) => {
  const c = controlOf(el) ?? el
  const text = c.getAttribute('aria-label') || c.innerText || c.getAttribute('placeholder') || c.title
  return text.replace(/\s*\n\s*/g, ', ').replace(/\s+/g, ' ').trim()
}

/** What the open page offers, read off its controls, so it never disagrees with them. */
const here = (): Entry[] => [...keyed()].filter(([, el]) => !el.closest('.rail')).map(([key, el]) => ({ group: 'On this page', name: words(el), key, run: () => use(el) })).filter((e) => e.name)

const go = (hash: string) => () => { location.hash = hash }

/** Ctrl+K: type, choose, Enter. */
export default function Palette({ entries }: { entries: Entry[] }) {
  const [page, setPage] = useState<Entry[] | null>(null)
  useKeys({ 'ctrl+k': () => setPage(here()) })
  return page && createPortal(<Open entries={[...page, ...entries]} close={() => setPage(null)} />, document.body)
}

function Open({ entries, close }: { entries: Entry[]; close: () => void }) {
  const box = useRef<HTMLDialogElement>(null)
  const list = useRef<HTMLUListElement>(null)
  const [query, setQuery] = useState('')
  const [at, setAt] = useState(0)
  const [sure, setSure] = useState<Entry | null>(null)
  const decisions = useItems('decisions')
  const needs = useItems('needs')
  const pools = useItems('pools')
  const candidates = useItems('candidates')
  useEffect(() => { box.current!.showModal() }, [])

  const all = useMemo<Entry[]>(() => [
    ...entries,
    ...decisions.filter((d) => d.chosen === null).map((d) => ({ group: 'Decisions', name: d.question, run: go(`organization/decisions/${d.id}`) })),
    ...needs.map((n) => ({ group: 'Forecasts', name: `${n.role}, ${n.region}`, run: go(`auswertung/${n.id}`) })),
    ...candidates.map((c) => ({ group: 'People', name: c.name, note: `${c.role}, ${c.region}`, run: go(`pipeline/${c.id}`) })),
    ...pools.filter((p) => p.status !== 'cold').map((p) => ({ group: 'Places', name: p.name, note: p.place || p.region, run: go(`pipeline/${p.id}`) })),
  ], [entries, decisions, needs, candidates, pools])

  const groups = useMemo(() => {
    if (sure) return [{ name: '', entries: [{ group: '', name: sure.confirm!.no, run: () => {} }, { group: '', name: sure.confirm!.yes, run: sure.run }] as Entry[] }]
    const scored = all.map((e) => ({ e, n: Math.max(fit(query, e.name), fit(query, `${e.name} ${e.note ?? ''} ${e.group}`) * 0.9) })).filter((x) => x.n > 0 && (query.trim() || FIRST.includes(x.e.group)))
    const names = [...new Set([...FIRST, ...scored.map((x) => x.e.group)])]
    return names.map((name) => {
      const own = scored.filter((x) => x.e.group === name).toSorted((a, b) => b.n - a.n)
      return { name, best: own[0]?.n ?? 0, entries: own.slice(0, query.trim() ? MOST : undefined).map((x) => x.e) }
    }).filter((g) => g.entries.length).toSorted((a, b) => (query.trim() ? b.best - a.best : 0))
  }, [all, query, sure])
  const flat = groups.flatMap((g) => g.entries)
  const current = Math.min(at, flat.length - 1)
  useEffect(() => { list.current?.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' }) }, [current, groups])

  const choose = (e?: Entry) => {
    if (!e) return
    if (e.confirm && !sure) { setSure(e); setQuery(''); return setAt(0) }
    box.current!.close()
    e.run()
  }
  const press = (e: KeyboardEvent) => {
    const ctrl = e.ctrlKey || e.metaKey
    const by = e.key === 'ArrowDown' || (ctrl && e.key === 'j') ? 1 : e.key === 'ArrowUp' || (ctrl && e.key === 'k') ? -1 : 0
    if (by) { e.preventDefault(); if (flat.length) setAt((current + by + flat.length) % flat.length) }
    else if (e.key === 'Enter' && !e.repeat && !e.nativeEvent.isComposing) { e.preventDefault(); choose(flat[current]) }
  }
  let n = -1
  return (
    <dialog ref={box} className="keys-palette" aria-label="Go to or do" onClose={close} onKeyDown={press} onClick={(e) => e.target === box.current && box.current.close()}>
      <input className="keys-palette__field" autoFocus role="combobox" aria-expanded aria-controls="keys-list" aria-activedescendant={`keys-${current}`} aria-label="Name, place, page or action" placeholder={sure ? `${sure.name}?` : 'Type a name, place, page or action'} readOnly={!!sure} value={query} onChange={(e) => { setQuery(e.target.value); setAt(0) }} />
      <ul ref={list} id="keys-list" role="listbox">
        {groups.map((g) => (
          <li key={g.name} role="group" aria-label={g.name}>
            {g.name && <span className="keys-palette__group">{g.name}</span>}
            <ul role="presentation">{g.entries.map((e) => {
              const i = ++n
              return (
                <li key={i} id={`keys-${i}`} role="option" aria-selected={i === current} onPointerMove={() => i !== current && setAt(i)} onClick={() => choose(e)}>
                  <span className="keys-palette__name">{e.name}{e.note && <span>{e.note}</span>}</span>
                  {e.key && <span className="keys-palette__keys">{e.key.split(' ').map((k) => <kbd key={k}>{k}</kbd>)}</span>}
                </li>
              )
            })}</ul>
          </li>
        ))}
        {flat.length === 0 && <li className="keys-palette__none">Nothing found</li>}
      </ul>
    </dialog>
  )
}
