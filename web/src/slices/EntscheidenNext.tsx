import { useEffect, useState } from 'react'
import { useItems } from '../api'

type Coming = { id: string; title: string; start: string; people: number | null; note: string; example: boolean }

/** Nichts zu entscheiden: dann steht hier, was als Nächstes kommt. */
export function Next() {
  const plans = useItems('plans')
  const [coming, setComing] = useState<Coming[]>([])
  useEffect(() => {
    let stale = false
    fetch('/api/entscheiden/kommendes').then((r) => r.json()).then((x) => stale || setComing(x))
    return () => { stale = true }
  }, [plans])
  return (
    <section className="hx-panel en-next">
      <h2>Nothing to decide. Next up:</h2>
      <ul>{coming.slice(0, 4).map((c) => (
        <li key={c.id}>
          <time>{new Date(c.start).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</time>
          <b>{c.title}</b>
          <span className="hx-ink-2">{c.people !== null ? `${c.people} people to find` : c.note}</span>
          
        </li>
      ))}</ul>
    </section>
  )
}
