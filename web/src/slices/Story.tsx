import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore, type MouseEvent } from 'react'
import { createPortal } from 'react-dom'
import { AppWindow, ChevronLeft, ChevronRight, Maximize, Maximize2, Minimize2, Pause, Play, X, type LucideIcon } from 'lucide-react'
import { STEPS } from './StoryFigures'
import StoryStage from './StoryStage'
import { typing, useKeys } from '../keys/registry'
import './story.css'

/** Opens the story over any page, makes it small and large again. */
export const STORY_KEY = 'y'
const LINK = '#/story'
const APP = '.app'

/** The step the story was left at, for the next time it opens. */
let left: number | null = null

function useMedia(query: string) {
  return useSyncExternalStore((on) => {
    const m = matchMedia(query)
    m.addEventListener('change', on)
    return () => m.removeEventListener('change', on)
  }, () => matchMedia(query).matches)
}

const fullScreen = () => void (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen())

type Size = 'large' | 'small'

/**
 * The story lies over the app: large it covers the page, small it plays in the corner while the page is used. The page stays mounted below.
 * `#/story` as a link opens it large, `#/story/play` starts it by itself for a recording. `hash` is the page App shows: a new one makes the story small.
 */
export function useStory(hash: string) {
  const [open, setOpen] = useState<null | { size: Size; play: boolean }>(() => (location.hash.startsWith(LINK) ? { size: 'large', play: location.hash === `${LINK}/play` } : null))
  const shown = useRef(hash)
  useLayoutEffect(() => {
    if (shown.current === hash) return
    shown.current = hash
    setOpen((was) => was && { ...was, size: 'small' })
  }, [hash])
  useKeys({ [STORY_KEY]: () => setOpen((was) => ({ size: was?.size === 'large' ? 'small' : 'large', play: !!was?.play })) }, true)
  useEffect(() => {
    const press = (e: KeyboardEvent) => {
      if (e.repeat || e.ctrlKey || e.metaKey || e.altKey || e.defaultPrevented || typing(e) || document.querySelector('dialog[open]')) return
      if (e.key === 'Escape') setOpen(null)
    }
    const link = (e: HashChangeEvent) => {
      if (!location.hash.startsWith(LINK)) return
      e.stopImmediatePropagation()
      setOpen({ size: 'large', play: location.hash === `${LINK}/play` })
      history.replaceState(null, '', new URL(e.oldURL).hash || '#organization')
    }
    addEventListener('keydown', press)
    addEventListener('hashchange', link, true)
    return () => { removeEventListener('keydown', press); removeEventListener('hashchange', link, true) }
  }, [])
  /* The address names the page again as soon as the page is what one sees. */
  useEffect(() => {
    if (open?.size !== 'large' && location.hash.startsWith(LINK)) history.replaceState(null, '', '#organization')
  }, [open])
  const resize = useCallback((size: Size | null) => setOpen((was) => size && { size, play: !!was?.play }), [])
  return open && <Story size={open.size} play={open.play} resize={resize} />
}

/** From "we need riders" to "hired and learned", one thought per step. */
function Story({ size, play: plays, resize }: { size: Size; play: boolean; resize: (size: Size | null) => void }) {
  const small = size === 'small'
  const tall = useMedia('(orientation: portrait)') && !small
  const still = useMedia('(prefers-reduced-motion: reduce)')
  const resume = plays ? null : left
  const [{ step, beat }, setAt] = useState({ step: resume ?? 0, beat: resume === null ? 0 : STEPS[resume].beats.length })
  const [playing, setPlaying] = useState(plays)
  const [idle, setIdle] = useState(false)
  const timers = useRef<number[]>([])
  const player = useRef<HTMLElement>(null)

  /** Forwards a step builds itself up, backwards it is already there. */
  const go = useCallback((to: number, built = false) => {
    if (to < 0 || to >= STEPS.length) return
    timers.current.forEach(clearTimeout)
    const { beats } = STEPS[to]
    const done = built || still
    left = to
    setAt({ step: to, beat: done ? beats.length : 0 })
    timers.current = done ? [] : beats.map((ms, i) => window.setTimeout(() => setAt({ step: to, beat: i + 1 }), ms))
  }, [still])

  useLayoutEffect(() => {
    if (small) return
    const root = document.documentElement, app = document.querySelector<HTMLElement>(APP), focus = document.activeElement as HTMLElement | null
    root.style.overflow = 'hidden'
    if (app) app.inert = true
    player.current!.focus({ preventScroll: true })
    return () => {
      root.style.overflow = ''
      if (app) app.inert = false
      player.current?.blur()
      focus?.focus?.({ preventScroll: true })
    }
  }, [small])
  useEffect(() => {
    go(resume ?? 0, resume !== null)
    return () => timers.current.forEach(clearTimeout)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (!playing || beat < STEPS[step].beats.length) return
    const t = setTimeout(() => go((step + 1) % STEPS.length), STEPS[step].hold + (still ? 2000 : 0))
    return () => clearTimeout(t)
  }, [playing, step, beat, still, go])

  const next = useCallback(() => go(step + 1), [go, step])
  const back = useCallback(() => go(step - 1, true), [go, step])
  const play = useCallback(() => {
    setPlaying(!playing)
    if (!playing && step === STEPS.length - 1) go(0)
  }, [playing, step, go])
  const [page, pageName] = STEPS[step].page
  const live = useCallback(() => {
    if (location.hash === page) resize('small')
    else location.hash = page
  }, [page, resize])

  useEffect(() => {
    if (small) return
    const press = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || e.key === STORY_KEY || e.key === 't' || e.key === 'g') return
      const on = (e.target as HTMLElement).closest?.('button, [role=button]')
      if (on && (e.key === 'Enter' || e.key === ' ')) {
        if (on instanceof SVGElement) { e.preventDefault(); on.dispatchEvent(new window.MouseEvent('click', { bubbles: true })) }
        return
      }
      if (e.key === 'ArrowRight' || e.key === 'ArrowDown' || e.key === 'PageDown' || (e.key === ' ' && !e.shiftKey)) next()
      else if (e.key === 'ArrowLeft' || e.key === 'ArrowUp' || e.key === 'PageUp' || e.key === ' ') back()
      else if (/^[0-9]$/.test(e.key)) go((Number(e.key) + 9) % 10)
      else if (e.key === 'Enter') live()
      else if (e.key === 'f') fullScreen()
      else if (e.key === 'p') play()
      else if (e.key === 'Escape') resize(null)
      else return
      e.preventDefault()
      e.stopImmediatePropagation()
    }
    addEventListener('keydown', press, true)
    return () => removeEventListener('keydown', press, true)
  }, [small, next, back, go, play, live, resize])

  useEffect(() => {
    let t = 0
    const wake = () => {
      setIdle(false)
      clearTimeout(t)
      t = window.setTimeout(() => setIdle(true), 2500)
    }
    wake()
    addEventListener('pointermove', wake)
    addEventListener('pointerdown', wake)
    return () => { clearTimeout(t); removeEventListener('pointermove', wake); removeEventListener('pointerdown', wake) }
  }, [])

  const click = (e: MouseEvent) => (small ? resize('large') : e.clientX < innerWidth / 3 ? back() : next())
  const button = (Icon: LucideIcon, name: string, tip: string, act: () => void, off = false) => (
    <button className="hx-btn hx-btn--ghost" aria-label={name} title={tip} disabled={off} onClick={(e) => { e.stopPropagation(); if (e.detail) e.currentTarget.blur(); act() }}><Icon size={20} /></button>
  )

  const view = (
    <section ref={player} tabIndex={-1} className="story" aria-label="The story" data-small={small || undefined} data-idle={idle || undefined} data-still={still || undefined} onClick={click} title={small ? `Large again (${STORY_KEY})` : undefined}>
      <StoryStage step={step} beat={beat} tall={tall} still={still} onJump={go} />
      <div className="story-bar" onClick={(e) => e.stopPropagation()}>
        {!small && button(ChevronLeft, 'Back', 'One step back (←)', back, step === 0)}
        {!small && button(ChevronRight, 'Next', 'Next step (→ or Space)', next, step === STEPS.length - 1)}
        {button(playing ? Pause : Play, playing ? 'Pause' : 'Play', playing ? `Stops at this step${small ? '' : ' (p)'}` : `Runs by itself, again and again${small ? '' : ' (p)'}`, play)}
        {!small && button(AppWindow, 'Live page', `Opens ${pageName} and makes the story small (Enter)`, live)}
        {!small && button(Maximize, 'Full screen', 'Fills the whole screen, or leaves it again (f)', fullScreen)}
        {small ? button(Maximize2, 'Large', `Large again (${STORY_KEY})`, () => resize('large')) : button(Minimize2, 'Small', `Plays on in the corner while you use the page (${STORY_KEY})`, () => resize('small'))}
        {button(X, 'Close', 'Closes the story (Esc)', () => resize(null))}
      </div>
    </section>
  )
  return createPortal(view, document.body)
}
