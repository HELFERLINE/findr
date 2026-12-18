import { useEffect, useMemo, useRef } from 'react'
import { LIGHT, LIME, PANE, PANES, VIEW, WORD } from './geometry'
import './intro.css'

/** Stage in logo coordinates: 16:9, logo centred and about two fifths of the width. */
const VB = { x: VIEW.x + VIEW.w / 2 - 260, y: VIEW.y + VIEW.h / 2 - 146, w: 520, h: 292 }
const C = { x: LIGHT.x + LIGHT.s / 2, y: LIGHT.y + LIGHT.s / 2 } // where all channels meet: the window that lights up
const K = VB.w / 2600 // the channels were drawn for a 2600 wide stage
const N = 150

/** Small seeded random, so the intro looks the same every time. */
function rng(seed: number) {
  return () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646
}

type Particle = { L: number; a: number; s: number; o: number; white: boolean; appear: number; pull: number; dur: number }

function particles(): Particle[] {
  const r = rng(7)
  return Array.from({ length: N }, () => {
    const far = Math.pow(r(), 0.8)
    const L = (220 + far * 1100) * K
    return {
      L,
      a: r() * 360,
      s: (4 + Math.round(r() * 9)) * K,
      o: 0.35 + r() * 0.65,
      white: r() < 0.12,
      appear: 80 + r() * 760,
      pull: 640 + far * 220 + r() * 220,
      dur: 380 + far * 170,
    }
  })
}

const ease = { in: 'cubic-bezier(.7,0,.84,0)', drive: 'cubic-bezier(.65,0,.25,1)', out: 'cubic-bezier(.22,1,.36,1)' }
const T = { panes: 1380, light: 1820, word: 2000, wordDur: 700, glow: 1820, hold: 3050, hand: 620 }
const spring: Keyframe[] = [{ transform: 'scale(0)' }, { transform: 'scale(1.4)', offset: 0.35 }, { transform: 'scale(.88)', offset: 0.62 }, { transform: 'scale(1.06)', offset: 0.82 }, { transform: 'scale(1)' }]

/**
 * The Kiosk intro: many channels converge into one window, the windows of the F pop in, that one lights up, the word follows.
 * Then the logo flies into `target` (the header logo, FindrLogo) and the stage fades. Click or any key skips.
 */
export default function FindrIntro({ target, onDone }: { target: () => Element | null; onDone: () => void }) {
  const root = useRef<HTMLDivElement>(null)
  const ps = useMemo(particles, [])

  useEffect(() => {
    const el = root.current!
    const q = <E extends Element = SVGElement>(s: string) => el.querySelector(s) as unknown as E
    const all = <E extends Element = SVGElement>(s: string) => Array.from(el.querySelectorAll(s)) as unknown as E[]
    const anims: Animation[] = []
    const run = (node: Element | null, k: Keyframe[], o: KeyframeAnimationOptions) => {
      if (!node) return
      const a = node.animate(k, { fill: 'both', ...o })
      anims.push(a)
      return a
    }
    let finished = false
    const still = matchMedia('(prefers-reduced-motion: reduce)').matches
    let timer = 0

    const handover = (fast: boolean) => {
      if (finished) return
      finished = true
      clearTimeout(timer)
      const logo = q<SVGSVGElement>('.findr-intro__logo')
      const mark = q<SVGGElement>('.findr-intro__mark')
      const dest = target()
      const d = fast ? 260 : T.hand
      for (const a of anims) if (fast) a.finish()
      const from = mark.getBoundingClientRect()
      const to = dest?.querySelector('g')?.getBoundingClientRect()
      if (!still && to && to.width && from.width) {
        const s = to.width / from.width
        const tx = to.left - from.left * s, ty = to.top - from.top * s
        logo.animate([{ transform: 'none' }, { transform: `translate(${tx}px,${ty}px) scale(${s})` }], { duration: d, easing: ease.drive, fill: 'both' })
        const ink = getComputedStyle(dest!.querySelector('svg')!).color
        const lit = getComputedStyle(dest!.querySelector('.findr-logo__light')!).fill
        mark.animate([{ color: '#fff' }, { color: ink }], { duration: d, easing: 'ease-in', fill: 'both' })
        q('.findr-intro__light')?.animate([{ fill: LIME }, { fill: lit }], { duration: d, easing: 'ease-in', fill: 'both' })
      } else {
        logo.animate([{ opacity: 1 }, { opacity: 0 }], { duration: d, fill: 'both' })
      }
      q('.findr-intro__fx')?.animate([{ opacity: 1 }, { opacity: 0 }], { duration: d * 0.5, fill: 'both' })
      el.animate([{ backgroundColor: 'rgba(5,6,7,1)' }, { backgroundColor: 'rgba(5,6,7,0)' }], { duration: d, easing: 'ease-in-out', fill: 'both' })
        .finished.then(() => {
          el.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 120, fill: 'both' }).finished.then(onDone)
        })
    }

    if (still) {
      el.classList.add('is-still')
      run(q('.findr-intro__logo'), [{ opacity: 0 }, { opacity: 1 }], { duration: 400 })
      all('.findr-intro__fx, .findr-intro__core').forEach((n) => (n as SVGElement).style.display = 'none')
      timer = window.setTimeout(() => handover(false), 1100)
    } else {
      // 1. Channels flicker in, then get pulled into one point.
      all('.findr-intro__p').forEach((g, i) => {
        const p = ps[i]
        const dot = g.querySelector('.findr-intro__dot'), wire = g.querySelector('line')
        run(dot, [{ opacity: 0 }, { opacity: p.o }, { opacity: 0.15 }, { opacity: p.o }, { opacity: 0.4 }, { opacity: p.o }], { delay: p.appear, duration: 320 })
        run(wire, [{ opacity: 0 }, { opacity: 0.22 }], { delay: p.appear + 120, duration: 300 })
        run(dot, [{ transform: `translate(${p.L}px,0)` }, { transform: 'translate(0,0)' }], { delay: p.pull, duration: p.dur, easing: ease.in })
        run(wire, [{ strokeDashoffset: '0px' }, { strokeDashoffset: `${p.L}px` }], { delay: p.pull, duration: p.dur, easing: ease.in })
        anims.push(dot!.animate([{ opacity: p.o }, { opacity: 0 }], { delay: p.pull + p.dur - 60, duration: 60, fill: 'forwards', composite: 'replace' }))
      })
      run(q('.findr-intro__core'), [{ transform: 'scale(0)', opacity: 0 }, { transform: 'scale(.6)', opacity: 0.9, offset: 0.7 }, { transform: 'scale(1)', opacity: 1 }], { delay: 900, duration: 620, easing: ease.out })
      run(q('.findr-intro__core'), [{ opacity: 1 }, { opacity: 0 }], { delay: T.light + 120, duration: 300, fill: 'forwards' })
      // 2. The windows of the F pop in, one after the other, with a little spring.
      all('.findr-intro__pane').forEach((n, i) => run(n, spring, { delay: T.panes + i * 55, duration: 520, easing: 'ease-out' }))
      // 3. The window the channels met in lights up.
      run(q('.findr-intro__light'), spring, { delay: T.light, duration: 560, easing: 'ease-out' })
      // 4. The word follows from the left.
      run(q('.findr-intro__clip-word'), [{ transform: 'scaleX(0)' }, { transform: 'scaleX(1)' }], { delay: T.word, duration: T.wordDur, easing: ease.drive })
      // 5. Short glow on arrival.
      run(q('.findr-intro__bloom'), [{ opacity: 0, transform: 'scale(.7)' }, { opacity: 0.55, transform: 'scale(1)', offset: 0.3 }, { opacity: 0, transform: 'scale(1.15)' }], { delay: T.glow, duration: 900, easing: 'ease-out' })
      run(q('.findr-intro__light'), [{ filter: 'drop-shadow(0 0 0 transparent)' }, { filter: `drop-shadow(0 0 6px ${LIME})`, offset: 0.3 }, { filter: 'drop-shadow(0 0 0 transparent)' }], { delay: T.glow, duration: 900 })
      timer = window.setTimeout(() => handover(false), T.hold)
    }

    const skip = (e: Event) => {
      e.preventDefault()
      e.stopImmediatePropagation()
      handover(true)
    }
    addEventListener('keydown', skip, true)
    el.addEventListener('pointerdown', skip)
    return () => {
      clearTimeout(timer)
      removeEventListener('keydown', skip, true)
      el.removeEventListener('pointerdown', skip)
      for (const a of anims) a.cancel()
    }
  }, [ps, target, onDone])

  const vb = `${VB.x} ${VB.y} ${VB.w} ${VB.h}`
  return (
    <div ref={root} className="findr-intro" aria-hidden="true">
      <svg className="findr-intro__fx" viewBox={vb} preserveAspectRatio="xMidYMid slice">
        <defs>
          <radialGradient id="findr-glow"><stop offset="0" stopColor={LIME} stopOpacity=".9" /><stop offset=".35" stopColor={LIME} stopOpacity=".25" /><stop offset="1" stopColor={LIME} stopOpacity="0" /></radialGradient>
        </defs>
        <ellipse className="findr-intro__bloom" cx={C.x} cy={C.y} rx="150" ry="52" fill="url(#findr-glow)" opacity="0" />
        <g transform={`translate(${C.x} ${C.y})`}>
          {ps.map((p, i) => (
            <g key={i} className="findr-intro__p" transform={`rotate(${p.a.toFixed(2)})`}>
              <line x1="0" y1="0" x2={p.L.toFixed(1)} y2="0" stroke={p.white ? '#fff' : LIME} strokeWidth={1.1 * K} strokeDasharray={`${p.L.toFixed(1)} ${(p.L * 2).toFixed(1)}`} opacity="0" />
              <g className="findr-intro__dot" opacity="0" style={{ transform: `translate(${p.L}px,0)` }}>
                <rect x={-p.s / 2} y={-p.s / 2} width={p.s} height={p.s} fill={p.white ? '#fff' : LIME} transform={`rotate(${(-p.a).toFixed(2)})`} />
              </g>
            </g>
          ))}
          <circle className="findr-intro__core" r="6" fill="url(#findr-glow)" opacity="0" />
        </g>
      </svg>
      <svg className="findr-intro__logo" viewBox={vb} preserveAspectRatio="xMidYMid slice">
        <defs>
          <clipPath id="findr-clip-word"><rect className="findr-intro__clip-word" x={LIGHT.x + LIGHT.s} y={VIEW.y - 8} width={VIEW.x + VIEW.w - LIGHT.x - LIGHT.s + 8} height={VIEW.h + 16} /></clipPath>
        </defs>
        <g className="findr-intro__mark" fill="currentColor" style={{ color: '#fff' }}>
          {PANES.map(([x, y]) => <rect key={`${x} ${y}`} className="findr-intro__pane" x={x} y={y} width={PANE} height={PANE} rx={2} />)}
          <rect className="findr-intro__light" x={LIGHT.x} y={LIGHT.y} width={LIGHT.s} height={LIGHT.s} rx={3} fill={LIME} />
          <path d={WORD} clipPath="url(#findr-clip-word)" />
        </g>
      </svg>
    </div>
  )
}
