import { useEffect, useRef } from 'react'

export type OrbState = 'idle' | 'listening' | 'thinking' | 'speaking'

/** Green, yellow, red: the color of the Chief Agent's stress, 0..1. */
export function stressColor(stress: number): [number, number, number] {
  const stops: [number, number, number][] = [[57, 255, 20], [198, 255, 0], [255, 230, 0], [255, 140, 0], [255, 59, 48]]
  const x = Math.max(0, Math.min(1, stress)) * (stops.length - 1), i = Math.min(stops.length - 2, Math.floor(x)), f = x - i
  return stops[i].map((v, k) => Math.round(v + (stops[i + 1][k] - v) * f)) as [number, number, number]
}

/** Der Chief Agent als Partikel-Kugel. Sie atmet im Ruhezustand, dreht schneller beim Nachdenken und schwingt beim Sprechen und Zuhören.
 *  `stress` (0..1): je höher, desto unruhiger, schneller und heller, die Farbe wandert von Grün über Gelb zu Rot. */
export default function Orb({ state = 'idle', size = 220, stress }: { state?: OrbState; size?: number; stress?: number }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const now = useRef(state)
  now.current = state
  const tense = useRef(stress)
  tense.current = stress

  useEffect(() => {
    const c = canvas.current
    if (!c) return
    const ctx = c.getContext('2d')!
    const dpr = Math.min(2, devicePixelRatio || 1)
    c.width = size * dpr
    c.height = size * dpr
    ctx.scale(dpr, dpr)
    const n = Math.round(size * 7)
    const golden = Math.PI * (3 - Math.sqrt(5))
    const pts = Array.from({ length: n }, (_, i) => {
      const y = 1 - (i / (n - 1)) * 2, r = Math.sqrt(1 - y * y), t = golden * i
      return [Math.cos(t) * r, y, Math.sin(t) * r, Math.random()]
    })
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
    let angle = 0, energy = 0, calm = tense.current ?? 0, frame = 0
    const draw = (time: number) => {
      const s = now.current, st = tense.current
      calm += ((st ?? 0) - calm) * 0.04
      const target = Math.max(s === 'speaking' ? 1 : s === 'listening' ? 0.7 : s === 'thinking' ? 0.45 : 0.12, calm * 0.85)
      energy += (target - energy) * 0.06
      angle += reduce ? 0 : 0.0025 + energy * 0.012 + calm * 0.02
      ctx.clearRect(0, 0, size, size)
      const R = size * 0.36, cx = size / 2, cy = size / 2
      const lime = st !== undefined ? stressColor(calm) : s === 'listening' ? [57, 255, 20] : s === 'speaking' ? [255, 230, 0] : [198, 255, 0]
      const jitter = reduce ? 0 : calm * calm * 0.05, beat = reduce ? 1 : 1 + calm * 0.05 * Math.max(0, Math.sin(time / (420 - 260 * calm))) ** 8
      for (const [x, y, z, seed] of pts) {
        const wobble = (reduce ? 1 : 1 + energy * 0.16 * Math.sin(time / (180 - 90 * calm) + seed * 12 + y * 6) + 0.02 * Math.sin(time / 900 + seed * 6)) * beat + jitter * (Math.random() - 0.5)
        const cos = Math.cos(angle), sin = Math.sin(angle)
        const rx = x * cos - z * sin, rz = x * sin + z * cos
        const tilt = 0.35, ry = y * Math.cos(tilt) - rz * Math.sin(tilt), rz2 = y * Math.sin(tilt) + rz * Math.cos(tilt)
        const depth = (rz2 + 1) / 2
        const px = cx + rx * R * wobble, py = cy + ry * R * wobble
        const glow = Math.min(1, depth * (0.25 + 0.75 * energy + 0.35 * calm) * (reduce ? 0.8 : 0.6 + 0.4 * Math.sin(time / (300 - 150 * calm) + seed * 20)))
        ctx.fillStyle = `rgba(${Math.round(235 - (235 - lime[0]) * glow)},${Math.round(240 - (240 - lime[1]) * glow)},${Math.round(235 - (235 - lime[2]) * glow)},${0.12 + depth * 0.75})`
        const d = 0.5 + depth * (1.1 + 0.5 * calm)
        ctx.fillRect(px - d / 2, py - d / 2, d, d)
      }
      frame = requestAnimationFrame(draw)
    }
    frame = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(frame)
  }, [size])

  return <canvas ref={canvas} className="orb" data-state={state} style={{ width: size, height: size }} aria-hidden />
}
