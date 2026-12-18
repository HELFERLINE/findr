import { useEffect, useRef } from 'react'
import { FRAMES, PLANS } from './StoryFigures'

/** Where the graph sits inside the drawing. `left`, `right`, `top`, `bottom` bound the plans themselves. */
export type Plot = { w: number; h: number; left: number; right: number; top: number; bottom: number; text: number }

const FIRST = 6, LAST = 11, LOW = 1700, HIGH = 30000
const WAVE = 420, MOVE = 900
export const EUR_TICKS = [20000, 10000, 5000, 2500]
export const WEEK_TICKS = Array.from({ length: LAST - FIRST + 1 }, (_, i) => FIRST + i)

export const weekX = (p: Plot, week: number) => p.left + ((week - FIRST + 0.5) / (LAST - FIRST + 1)) * (p.right - p.left)
export const eurY = (p: Plot, eur: number) => p.bottom - (Math.log(eur / LOW) / Math.log(HIGH / LOW)) * (p.bottom - p.top)

type Rgb = [number, number, number]
const ease = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2)
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const euro = (n: number) => `€${(Math.round(n / 10) * 10).toLocaleString('en-US')}`

/** 1 for a share of good interviews of 58 % and more, 0 for 20 % and less. */
export const goodness = (percent: number) => Math.min(1, Math.max(0, (percent - 20) / 38))
const shade = (c: Rgb[], q: number) => { const [a, b, t] = q < 0.5 ? [c[0], c[1], q / 0.5] : [c[1], c[2], (q - 0.5) / 0.5]; return a.map((v, i) => Math.round(mix(v, b[i], t))) as Rgb }

/**
 * Every plan the forecast could propose: one point per split of the 20 people over the channels, week by week from left to
 * right, price upwards. Inside a week's column the sideways place means nothing. `frame` is the number of interviews seen, -1 before the graph opens.
 */
export default function StoryGraph({ frame, plot, still }: { frame: number; plot: Plot; still: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const state = useRef({ now: new Float32Array(PLANS.length * 4), edge: [] as number[], x: 0, y: 0, eur: 0, seen: 0, frame: 0 })

  useEffect(() => {
    const el = canvas.current!, ctx = el.getContext('2d')!, s = state.current, p = plot
    const bandwidth = (p.right - p.left) / WEEK_TICKS.length
    if (frame >= 0) s.frame = frame
    const shown = s.frame, f = FRAMES[shown], start = performance.now()
    const opening = frame >= 0 && s.seen < 0.01
    const reach = f.edge.slice(FIRST - 1).map((eur) => (eur === null ? p.top - 40 : eurY(p, eur)))
    const to = { x: weekX(p, f.plan.weeks), y: eurY(p, f.plan.eur), eur: f.plan.eur, seen: frame < 0 ? 0 : 1 }
    const goal = new Float32Array(PLANS.length * 4)
    PLANS.forEach((plan, i) => {
      const [week, tens, percent] = plan.slice(shown * 3, shown * 3 + 3)
      const inside = frame >= 0 && week <= LAST && tens * 10 <= HIGH
      goal.set([weekX(p, Math.min(week, LAST + 1.2)) + (((i * 0.618034) % 1) - 0.5) * bandwidth * 0.84, eurY(p, tens * 10), goodness(percent), inside ? 1 : 0], i * 4)
      if (opening) s.now.set([to.x, to.y, goodness(percent), 0], i * 4)
    })
    if (opening) Object.assign(s, { x: to.x, y: to.y, eur: to.eur, edge: reach })
    const from = { ...s, now: s.now.slice(), edge: s.edge.length ? s.edge.slice() : reach }
    const far = Math.hypot(p.right - p.left, p.bottom - p.top)
    const length = frame < 0 ? 260 : MOVE
    let raf = 0
    let colours: { ramp: Rgb[]; ink: string; page: string; edge: string; dark: boolean }
    const paint = () => {
      const root = getComputedStyle(document.documentElement), probe = document.createElement('canvas').getContext('2d')!
      const rgb = (name: string): Rgb => { probe.fillStyle = root.getPropertyValue(name).trim(); const n = parseInt(String(probe.fillStyle).slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255] }
      colours = { ramp: [rgb('--muted'), rgb('--teal'), rgb('--ok')], ink: root.getPropertyValue('--ink'), page: root.getPropertyValue('--page'), edge: root.getPropertyValue('--violet'), dark: document.documentElement.classList.contains('dark-mode-theme') }
    }
    const draw = () => {
      const t = still ? 1e9 : performance.now() - start
      const main = ease(Math.min(1, Math.max(0, (t - (opening ? 0 : WAVE * 0.5)) / length)))
      const wide = el.clientWidth, high = el.clientHeight, ratio = Math.min(2, devicePixelRatio || 1)
      if (el.width !== Math.round(wide * ratio) || el.height !== Math.round(high * ratio)) { el.width = Math.round(wide * ratio); el.height = Math.round(high * ratio) }
      const k = Math.min(wide / p.w, high / p.h)
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
      ctx.clearRect(0, 0, wide, high)
      ctx.setTransform(ratio * k, 0, 0, ratio * k, (ratio * (wide - p.w * k)) / 2, (ratio * (high - p.h * k)) / 2)
      s.seen = mix(from.seen, to.seen, main)
      for (let i = 0; i < PLANS.length; i++) {
        const o = i * 4, gx = goal[o], gy = goal[o + 1]
        const wait = frame < 0 ? 0 : opening ? (Math.hypot(gx - to.x, gy - to.y) / far) * 700 : (1 - (gx - p.left) / (p.right - p.left)) * WAVE
        const m = ease(Math.min(1, Math.max(0, (t - wait) / length)))
        for (let j = 0; j < 4; j++) s.now[o + j] = mix(from.now[o + j], goal[o + j], m)
        const alpha = s.now[o + 3]
        if (alpha < 0.01) continue
        const q = s.now[o + 2], [r, g, b] = shade(colours.ramp, q)
        ctx.fillStyle = `rgba(${r},${g},${b},${alpha * (colours.dark ? 0.5 + 0.45 * q : 0.4 + 0.45 * q)})`
        ctx.beginPath()
        ctx.arc(s.now[o], s.now[o + 1], 2.4 + 5.6 * q, 0, 7)
        ctx.fill()
      }
      s.edge = reach.map((y, i) => mix(from.edge[i], y, main))
      s.x = mix(from.x, to.x, main); s.y = mix(from.y, to.y, main); s.eur = mix(from.eur, to.eur, main)
      if (s.seen > 0.01) {
        const steps = (ys: number[]) => {
          ctx.beginPath()
          let on = false
          ys.forEach((y, i) => {
            if (y < p.top - 20) return
            if (!on) ctx.moveTo(p.left + i * bandwidth, p.top - 16)
            on = true
            ctx.lineTo(p.left + i * bandwidth, y)
            ctx.lineTo(p.left + (i + 1) * bandwidth, y)
          })
        }
        ctx.lineJoin = 'round'; ctx.lineCap = 'round'
        if (shown > 0) {
          ctx.globalAlpha = s.seen * 0.45; ctx.strokeStyle = colours.edge; ctx.lineWidth = 2; ctx.setLineDash([2, 8])
          steps(FRAMES[0].edge.slice(FIRST - 1).map((eur) => (eur === null ? p.top - 40 : eurY(p, eur)))); ctx.stroke(); ctx.setLineDash([])
        }
        ctx.strokeStyle = colours.edge
        steps(s.edge)
        ctx.globalAlpha = s.seen * 0.2; ctx.lineWidth = 14; ctx.stroke()
        ctx.globalAlpha = s.seen; ctx.lineWidth = 4; ctx.stroke()

        const way = FRAMES.slice(0, shown).map((x) => [weekX(p, x.plan.weeks), eurY(p, x.plan.eur)]).concat([[s.x, s.y]])
        ctx.strokeStyle = ctx.fillStyle = colours.ink
        ctx.globalAlpha = s.seen * 0.75; ctx.lineWidth = 3
        ctx.beginPath(); way.forEach(([x, y]) => ctx.lineTo(x, y)); ctx.stroke()
        ctx.globalAlpha = s.seen
        way.slice(0, -1).forEach(([x, y]) => { ctx.beginPath(); ctx.arc(x, y, 6, 0, 7); ctx.fill() })
        ctx.beginPath(); ctx.arc(s.x, s.y, 17, 0, 7); ctx.fillStyle = colours.page; ctx.fill()
        ctx.beginPath(); ctx.arc(s.x, s.y, 13, 0, 7); ctx.fillStyle = colours.ink; ctx.fill()
        ctx.font = `600 ${p.text}px 'Inter Variable', Inter, system-ui, sans-serif`; ctx.textAlign = 'right'; ctx.textBaseline = 'top'
        const label = euro(s.eur), half = ctx.measureText(label).width / 2
        ctx.fillText(label, s.x + Math.min(half, bandwidth / 2 - 10), s.y + 30)
      }
      const last = WAVE + length + (opening ? 400 : 0)
      raf = !still && t < last ? requestAnimationFrame(draw) : 0
    }
    const again = () => { paint(); if (!raf) draw() }
    paint(); draw()
    const mode = new MutationObserver(again)
    mode.observe(document.documentElement, { attributeFilter: ['class'] })
    const size = new ResizeObserver(again)
    size.observe(el)
    return () => { cancelAnimationFrame(raf); mode.disconnect(); size.disconnect() }
  }, [frame, plot, still])

  return <canvas ref={canvas} className="story-graph" aria-hidden />
}
