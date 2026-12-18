import { useEffect, useMemo, useRef, useState } from 'react'
import { Minus } from 'lucide-react'
import { loadLive, useWorld } from '../data/europe'
import { eur, useLive, type Overview } from '../slices/management/data'
import { useDark } from '../theme'
import { compute, type Item, type Progress as P } from './compute'
import './progress.css'

const KEY = 'findr.progress.small'

/** Counts a number up or down to its new value. */
function useTween(to: number) {
  const [v, setV] = useState(0)
  const from = useRef(0)
  useEffect(() => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) { from.current = to; setV(to); return }
    const start = performance.now(), a = from.current
    let raf = 0
    const step = (now: number) => {
      const k = Math.min(1, (now - start) / 900), e = 1 - Math.pow(1 - k, 3)
      const x = a + (to - a) * e
      from.current = x; setV(x)
      if (k < 1) raf = requestAnimationFrame(step)
    }
    raf = requestAnimationFrame(step)
    return () => cancelAnimationFrame(raf)
  }, [to])
  return v
}

function useProgress(): P {
  const o = useLive<Overview>('overview')
  const v = useWorld()
  useEffect(() => { if (o) void loadLive() }, [o])
  return useMemo(() => compute(o), [o, v])
}

function Ring({ value, size }: { value: number; size: number }) {
  const r = size / 2 - 3, c = 2 * Math.PI * r
  return (
    <svg className="pw-ring" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden>
      <circle cx={size / 2} cy={size / 2} r={r} className="pw-ring__track" />
      <circle cx={size / 2} cy={size / 2} r={r} className="pw-ring__fill" strokeDasharray={c} strokeDashoffset={c * (1 - value)} />
    </svg>
  )
}

function Bar({ value, expected }: { value: number; expected?: number }) {
  return (
    <span className="pw-bar">
      <span className="pw-bar__fill" style={{ width: `${Math.round(value * 100)}%` }}><i /></span>
      {expected !== undefined && <span className="pw-bar__plan" style={{ left: `${Math.round(expected * 100)}%` }} title="Where the plan expects us today" />}
    </span>
  )
}

function Row({ i }: { i: Item }) {
  const tone = i.days > 7 ? 'serious' : 'ok'
  return (
    <li>
      <span className="pw-row__name">{i.name}<small>{i.kind}</small></span>
      <Bar value={i.actual} expected={i.expected} />
      <b>{Math.round(i.actual * 100)}%</b>
      <span className="hx-badge" data-tone={tone}>{i.days > 7 ? `${i.days}d late` : i.days < -7 ? 'Ahead' : 'On track'}</span>
    </li>
  )
}

/** Overall progress of all expansions and tasks, bottom right on every page; `big` is the kiosk version. `always` keeps it on a page that otherwise hides the floating card (the phone kiosk). */
export default function Progress({ big = false, always = false }: { big?: boolean; always?: boolean }) {
  const p = useProgress()
  const dark = useDark()
  const [hash, setHash] = useState(location.hash)
  useEffect(() => { const f = () => setHash(location.hash); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f) }, [])
  const [small, setSmall] = useState(() => localStorage.getItem(KEY) !== '0')
  const [open, setOpen] = useState(false)
  const shown = useTween(p.overall)
  if (!always && !big && (/kiosk|^#board|^#\/story|^#\/welcome/.test(hash.replace(/^#(organization|management)\//, '#')) || hash.includes('/offices'))) return null
  if (!p.items.length) return null
  const toggle = (s: boolean) => { setSmall(s); localStorage.setItem(KEY, s ? '1' : '0') }
  const cls = `pw${big ? ' pw--big' : ''}${dark ? ' mc dark-mode-theme' : ''}`
  const pct = Math.round(shown * 100)
  const title = `Overall progress ${pct}%, plan ${Math.round(p.expected * 100)}% by today. Time: ${p.time.label}. Cost: ${p.cost.label}.`
  if (small && !big) {
    return (
      <button className={`${cls} pw--small`} onClick={() => toggle(false)} title={title} aria-label={title}>
        <Ring value={shown} size={40} /><span>{pct}</span>
      </button>
    )
  }
  return (
    <section className={`${cls} m-glass--lens`} data-open={open || undefined} aria-label="Overall progress"
      onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <div className="pw-head" onClick={() => setOpen((x) => !x)}>
        <Ring value={shown} size={big ? 72 : 44} />
        <div className="pw-main">
          <span className="pw-label">Overall progress{big && ', all expansions and tasks'}</span>
          <span className="pw-num">{pct}<small>%</small></span>
          <Bar value={shown} expected={p.expected} />
        </div>
        {!big && <button className="hx-btn hx-btn--ghost hx-btn--icon hx-btn--sm pw-min" onClick={(e) => { e.stopPropagation(); toggle(true) }} aria-label="Make small" title="Make small"><Minus size={14} /></button>}
      </div>
      <div className="pw-chips">
        <span className="hx-badge" data-tone={p.time.tone || undefined}><small>Time</small>{p.time.label}</span>
        <span className="hx-badge" data-tone={p.cost.tone || undefined}><small>Cost</small>{p.cost.label}</span>
        {big && open && <span className="hx-badge"><small>Spent</small>{eur(p.spent)} of {eur(p.budget)}</span>}
      </div>
      <ul className="pw-list">{p.items.slice(0, big ? 6 : 5).map((i) => <Row key={i.id} i={i} />)}</ul>
    </section>
  )
}
