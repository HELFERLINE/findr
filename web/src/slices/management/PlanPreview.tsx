import { useEffect, useState } from 'react'
import { ArrowRight, Eye } from 'lucide-react'
import { eur } from './data'

type Situation = { missing: number; options: { label: string; cost_eur: number; weeks: number }[] }
type Preview = { unclear: string; changes: { why: string }[]; before: Situation; after: Situation }

/** What a plan would change, worked out by the forecast before anything is saved. */
export default function PlanPreview({ text }: { text: string }) {
  const [p, setP] = useState<Preview | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => setP(null), [text])
  if (!text.trim()) return null
  const look = async () => {
    setBusy(true)
    try {
      const r = await fetch('/api/auswertung/vorschau', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text }) })
      if (r.ok) setP(await r.json())
      else setP({ unclear: `The forecast could not read that (${r.status}).`, changes: [], before: { missing: 0, options: [] }, after: { missing: 0, options: [] } })
    } catch {
      setP({ unclear: 'Server not reachable. Try again in a moment.', changes: [], before: { missing: 0, options: [] }, after: { missing: 0, options: [] } })
    } finally {
      setBusy(false)
    }
  }
  if (!p) return <div className="hx-row"><button type="button" className="hx-btn hx-btn--sm" disabled={busy} onClick={look}>{busy ? <span className="hx-spinner" /> : <Eye size={14} />}See the effect before you save</button></div>
  if (!p.changes.length) return <p className="hx-ink-2">{p.unclear || 'This changes nothing in the forecast.'}</p>
  const way = p.after.options[0]
  return (
    <div className="hx-stack" aria-live="polite">
      <div className="hx-row"><b>{p.before.missing} missing</b><ArrowRight size={16} /><b className="neon">{p.after.missing} missing</b>
        {way && <span className="hx-ink-2">{eur(way.cost_eur)}, {way.weeks} weeks to find them</span>}</div>
      {p.changes.map((c) => <p key={c.why} className="hx-ink-2">{c.why}</p>)}
      {p.unclear && <p className="hx-ink-2">{p.unclear}</p>}
    </div>
  )
}
