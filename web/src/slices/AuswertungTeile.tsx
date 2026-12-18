import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export type Way = { label: string; weeks: number; cost_eur: number; lost_eur: number; late: number; hires: { key: string; channel: string; count: number }[]; arrivals: { key: string; week: number }[] }
export type Channel = { key: string; name: string; short: string; eur_per_hire: number; assumed_eur_per_hire: number; talks: number; passed: number }
export type Driver = { name: string; status: string; confidence: number; effect_pct: number; counted_pct: number; some: boolean; weeks: string[] }
export type Week = { week: string; jobs: number; by_trend: number; required: number }
export type Situation = {
  new: boolean; like: string | null; place: string
  plan: Way | null; asked: (Way | null)[]; hired: number
  unit: string; examples: string[]; region: string; role: string; start: string; weeks_to_start: number; jobs: number; jobs_margin: number; required: number; by_trend: number; wanted: number; available: number; missing: number
  jobs_per_person: number; example: boolean
  history: Week[]; forecast: (Week & { base: number; margin: number })[]
  drivers: Driver[]; ruled_out: { name: string; raw_pct: number; detrended_pct: number }[]; peak: { people: number; drivers: string[]; form: string } | null
  ways: Way[]; options: Way[]
  channels: Channel[]
}
export type Move = { decision_id: string; question: string; source: string; target: string; count: number; amount_eur: number; save_eur: number; save_cost_eur: number; save_lost_eur: number; weeks_earlier: number }
export type Now = Situation & {
  cases: { region: string; role: string; place: string; missing: number | null }[]
  inputs: { id: string; text: string; unclear: string }[]
  move: Move | null
  planned: Record<string, number>
  question: { decision_id: string; chosen: number | null; reason: string; labels: string[] } | null
}
export type Preview = { region: string; role: string; opens: boolean; planned: Record<string, number>; changes: { why: string }[]; unclear: string; before: Situation; after: Situation }

export const date = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
export const weeks = (n: number) => `${n} ${n === 1 ? 'week' : 'weeks'}`
const NAMES: Record<string, string> = { vermittler: 'Agency' }
export const channelName = (c: { key: string; short: string }) => NAMES[c.key] ?? c.short[0].toUpperCase() + c.short.slice(1)

export const Person = ({ ch, state = '', title }: { ch?: string; state?: string; title?: string }) => (
  <svg className={`aw-p ${state}`} data-ch={ch} viewBox="0 0 12 14" aria-hidden>
    {title && <title>{title}</title>}
    <circle cx="6" cy="3.6" r="2.7" /><path d="M1 13v-1.6A4 4 0 0 1 5 7.4h2a4 4 0 0 1 4 4V13Z" />
    {state.includes('hired') && <path className="tick" d="m3.7 10 1.7 1.6 3-3.2" />}
  </svg>
)

/** Was eine Aktion tut, nach kurzem Warten; ihre Taste, solange Strg gehalten wird. */
export const Tip = ({ text, k, children }: { text: ReactNode; k?: string; children: ReactNode }) => (
  <span className="aw-tipped" data-key={k}>{children}<span className="aw-tip" role="tooltip">{text}</span></span>
)

export function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current!.showModal() }, [])
  return (
    <dialog ref={ref} className="aw-dialog" aria-label={title} onClose={close} onClick={(e) => e.target === ref.current && ref.current.close()}>
      <div className="aw-dialog__in">
        <header><h2 className="hx-panel__title">{title}</h2><span className="hx-spacer" /><button className="hx-btn hx-btn--ghost hx-btn--icon" aria-label="Close" onClick={() => ref.current!.close()}><X size={16} /></button></header>
        {children}
      </div>
    </dialog>
  )
}
