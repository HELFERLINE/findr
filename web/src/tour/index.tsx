import { useEffect, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { MousePointerClick, Pause, Play, X } from 'lucide-react'
import { still } from '../motion/still'
import { Hand, Left, hide, show } from './hand'
import { STATIONS } from './stations'
import './tour.css'

/** Findr uses itself: a pointer goes through the real pages, the server does the work, and the date runs ahead between two stations. */
type State = { mode: 'off' | 'ask' | 'on' | 'paused' | 'stopped' | 'busy'; at: number; line: string }
const OFF: State = { mode: 'off', at: 0, line: '' }
const CONTINUE_MS = 8000
const AGAIN = 'findr.tour'
const HOME = '#organization'

let state = OFF
let turn = 0
let closing = 0
const watchers = new Set<() => void>()
const put = (next: Partial<State>) => {
  state = { ...state, ...next }
  document.documentElement.toggleAttribute('data-tour', state.mode !== 'off')
  watchers.forEach((w) => w())
}

/** Waits while the demo is paused; throws for a run that is over. */
const gate = (mine: number) => ({
  open: async () => {
    while (turn === mine && state.mode === 'paused') await new Promise<void>((done) => { const on = () => { watchers.delete(on); done() }; watchers.add(on) })
    if (turn !== mine) throw new Left()
  },
})

async function play(from: number) {
  const mine = ++turn
  clearTimeout(closing)
  show()
  const hand = new Hand(gate(mine))
  for (let at = from; at < STATIONS.length; at++) {
    put({ mode: 'on', at, line: '' })
    try {
      await STATIONS[at].run(hand, (line) => { if (turn === mine) put({ line }) })
    } catch (e) {
      if (e instanceof Left || turn !== mine) return
      console.warn('Demo station left out', at, e)
    }
    if (turn !== mine) return
  }
  end()
}

function end() {
  turn++
  clearTimeout(closing)
  hide()
  put(OFF)
}

/** The person took over: everything stays as it is, and the demo can go on for a few seconds. */
function stop() {
  turn++
  hide()
  put({ mode: 'stopped' })
  closing = window.setTimeout(end, CONTINUE_MS)
}

/** Nothing entered since the start: no search, no plan beside the example, and only questions older than it are answered. */
async function untouched() {
  const list = (kind: string) => fetch(`/api/${kind}`).then((r) => r.json() as Promise<{ at: number; chosen?: number | null }[]>)
  const [runs, decisions, plans] = await Promise.all([list('kaltstarts'), list('decisions'), list('plans')])
  return !runs.length && plans.length < 2 && !decisions.some((d) => d.chosen !== null && d.at >= (plans[0]?.at ?? 0))
}

export async function startTour() {
  if (state.mode === 'on' || state.mode === 'busy') return
  put({ mode: 'busy', at: 0, line: '' })
  try {
    if (await untouched()) await play(0)
    else put({ mode: 'ask' })
  } catch { end() }
}

async function startOver() {
  put({ mode: 'busy' })
  const r = await fetch('/api/reset', { method: 'POST' }).catch(() => null)
  if (!r?.ok) return put({ mode: 'ask' })
  sessionStorage.setItem(AGAIN, '1')
  history.replaceState(null, '', HOME)
  location.reload()
}

/* Installed before the app's own key listener, so Space and Esc reach the demo first. Its own clicks are not trusted events and never stop it. */
addEventListener('keydown', (e) => {
  if (!e.isTrusted || !['on', 'paused', 'stopped', 'ask'].includes(state.mode) || ['Shift', 'Control', 'Alt', 'Meta'].includes(e.key)) return
  const take = () => { e.preventDefault(); e.stopImmediatePropagation() }
  if (e.key === 'Escape') { take(); return end() }
  if (state.mode !== 'on' && state.mode !== 'paused') return
  if (e.key === ' ') { take(); return put({ mode: state.mode === 'on' ? 'paused' : 'on' }) }
  if ((e.target as Element).closest?.('.tour-bar')) return
  stop()
}, true)
addEventListener('pointerdown', (e) => {
  if (e.isTrusted && (state.mode === 'on' || state.mode === 'paused') && !(e.target as Element).closest?.('.tour-bar')) stop()
}, true)

const wanted = () => location.hash.startsWith('#/?tour') || new URLSearchParams(location.search).has('tour')

const DAY = 86_400_000

/** The date runs to the station's day, one day after the other. */
function When({ day }: { day: string }) {
  const to = Date.parse(day)
  const [now, setNow] = useState(to)
  useEffect(() => {
    if (now === to) return
    const t = setTimeout(() => setNow(still() || now > to ? to : now + DAY), 110)
    return () => clearTimeout(t)
  }, [now, to])
  return <time dateTime={day}>{new Date(now).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' })}</time>
}

/** The button in the side bar; the bar at the lower edge is there only while the demo runs. */
export default function Tour() {
  const { mode, at, line } = useSyncExternalStore((on) => { watchers.add(on); return () => watchers.delete(on) }, () => state)
  useEffect(() => {
    const link = () => {
      if (!wanted()) return
      history.replaceState(null, '', location.pathname + HOME)
      dispatchEvent(new HashChangeEvent('hashchange'))
      startTour()
    }
    if (sessionStorage.getItem(AGAIN)) { sessionStorage.removeItem(AGAIN); startTour() } else link()
    addEventListener('hashchange', link)
    return () => removeEventListener('hashchange', link)
  }, [])
  return <>
    <button className="rail__dark" data-key="g o" onClick={startTour} title="Findr uses itself for a minute and a half (g o)"><MousePointerClick size={18} />Demo</button>
    {mode !== 'off' && createPortal(
      <section className="tour-bar mc" aria-label="Demo" data-mode={mode}>
        {mode === 'ask' ? <>
          <p>The demo starts over and deletes your entries.</p>
          <button className="hx-btn hx-btn--primary" onClick={startOver}>Delete and play</button>
          <button className="hx-btn hx-btn--ghost" onClick={end}>Cancel</button>
        </> : mode === 'busy' ? <p><span className="hx-spinner" /></p> : <>
          <span className="tour-bar__when"><When day={STATIONS[at].date} /><small>Demo, time sped up</small></span>
          <p aria-live="polite" key={line}>{line}</p>
          <span className="tour-bar__do">
            <span className="tour-bar__at" role="img" aria-label={`Part ${at + 1} of ${STATIONS.length}`}>{STATIONS.map((_, i) => <i key={i} data-on={i <= at || undefined} />)}</span>
            {mode === 'stopped'
              ? <button className="hx-btn" onClick={() => play(at)}><Play size={16} />Continue</button>
              : <button className="hx-btn hx-btn--ghost hx-btn--icon" title={mode === 'paused' ? 'Go on (Space)' : 'Pause (Space)'} aria-label={mode === 'paused' ? 'Go on' : 'Pause'} onClick={() => put({ mode: mode === 'paused' ? 'on' : 'paused' })}>{mode === 'paused' ? <Play size={18} /> : <Pause size={18} />}</button>}
            <button className="hx-btn hx-btn--ghost hx-btn--icon" title="End the demo (Esc)" aria-label="End the demo" onClick={end}><X size={18} /></button>
          </span>
        </>}
      </section>, document.body)}
  </>
}
