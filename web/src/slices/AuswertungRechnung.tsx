import { useState } from 'react'
import { Check, CircleHelp, CloudRain } from 'lucide-react'
import { type Now, type Situation } from './AuswertungTeile'

/** Von Aufträgen zu fehlenden Leuten, als Rechnung. */
export function Rechnung({ s }: { s: Situation }) {
  const top = s.required - Math.max(s.by_trend, s.available - s.hired)
  const parts: [string, string | number, string][] = [
    ['', s.jobs, `${s.unit} a week`], ['÷', s.jobs_per_person, 'per person'], ['=', s.by_trend, 'needed'],
    ...(top > 0 ? [['+', top, 'asked for on top'] as [string, number, string]] : []),
    ['−', s.available, 'available'], ['=', s.missing, 'missing'],
  ]
  return <div className="aw-sum">{parts.map(([sign, n, what], i) => <span key={i}>{sign && <i>{sign}</i>}<span><b>{n}</b><small>{what}</small></span></span>)}</div>
}

/** Die Sätze, die schon in der Prognose stecken. */
export const Included = ({ inputs }: { inputs: Now['inputs'] }) => inputs.length > 0 && (
  <ul className="aw-inputs">{inputs.map((i) => <li key={i.id} title={i.unclear || undefined}>{i.unclear ? <CircleHelp size={16} /> : <Check size={16} />}<span>{i.text}{i.unclear && <small>{i.unclear}</small>}</span></li>)}</ul>
)

export const percent = (n: number) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(n)}%`

/** Der Researcher sucht Regen, Feiertage und Events. Das Ergebnis kommt über den Strom zurück in die Prognose. */
export function Ask({ s }: { s: Situation }) {
  const [busy, setBusy] = useState(false)
  const ask = async () => {
    setBusy(true)
    await fetch('/api/suche/research/run', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ region: s.region, role: s.role }) }).catch(() => {})
    setBusy(false)
  }
  return <button className="hx-btn" disabled={busy} onClick={ask}>{busy ? <span className="hx-spinner" /> : <CloudRain size={16} />}Look for rain, holidays and events</button>
}

/** Was auf den ersten Blick wie eine Ursache aussah und keine ist. */
export const RuledOut = ({ s }: { s: Situation }) => s.ruled_out.map((d) => (
  <p key={d.name} className="hx-hint">{`${d.name} (ruled out): ${percent(d.raw_pct)} orders at first sight, but ${percent(d.detrended_pct)} once general growth is taken out.`}</p>
))
