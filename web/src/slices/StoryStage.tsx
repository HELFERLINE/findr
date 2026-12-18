import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { Bike, Building2, Check, Hammer, HeartPulse, Megaphone, Newspaper, Pointer, Send, Sparkles, Stethoscope, Truck, User, UsersRound, Wrench, X, Zap, type LucideIcon } from 'lucide-react'
import FindrLogo from '../brand/FindrLogo'
import { ADS, BIG_AD, CHANNELS, EARLY, FRAMES, GUEST, MARKS, MISSING, PEOPLE, SOURCES, STEPS, TEAM, WAYS, type Channel, type Source } from './StoryFigures'
import StoryGraph, { EUR_TICKS, WEEK_TICKS, eurY, goodness, weekX, type Plot } from './StoryGraph'

type Point = [number, number]
type Box = [x: number, y: number, w: number, h: number]
type Look = 'team' | 'gap' | 'found' | 'talked' | 'hired'
type Spot = { x: number; y: number; s: number; look: Look; o?: number; wait?: number }

const SENTENCE = 'We need 20 riders in Singapore from January.'
const CHANNEL_ICONS: Record<Channel, LucideIcon> = { board: Newspaper, social: Megaphone, direct: Send, team: UsersRound }
const SOURCE_ICONS: Record<Source, LucideIcon> = { jobboerse: Newspaper, social: Megaphone, ansprache: Send, empfehlung: UsersRound, vermittler: Building2 }
const ROLES: LucideIcon[] = [Stethoscope, Wrench, Zap, Bike, Hammer, Truck, HeartPulse]
/** Position of each person among those of the same channel. */
const NTH = PEOPLE.map(([c], i) => PEOPLE.slice(0, i).filter((p) => p[0] === c).length)
const COUNT = (c: Channel) => PEOPLE.filter((p) => p[0] === c).length
const spread = (i: number, n: number, gap: number) => (i - (n - 1) / 2) * gap

/** Every coordinate of the two layouts, wide (1600 × 900) and tall (780 × 1560). */
const WIDE = {
  w: 1600, h: 900, mid: 800, title: 118, fs: 60,
  people: [270, 1330] as Point, weekly: (w: number) => 360 + w * 58.6, orders: (n: number) => 742 - n * 11.6, stackScale: 1.75, ahead: 262,
  say: -170, sayDown: 110,
  end: (n: number): Point => [800 + spread(n % 10, 10, 126), 520 + Math.floor(n / 10) * 150], endScale: 3.1, logo: [800, 270, 130] as [number, number, number],
  speaker: [262, 430] as Point, bubble: [348, 370, 1046, 120] as Box, tail: 'M348 412L326 430L348 448',
  team: (i: number): Point => [300 + (i % 3) * 80, 378 + Math.floor(i / 3) * 110],
  gap: (n: number): Point => [580 + (n % 10) * 80, 378 + Math.floor(n / 10) * 110], gapScale: 1.6,
  row: (r: number) => 330 + r * 180, week: (w: number) => 480 + w * 76, markScale: 0.8, stack: 25,
  wayName: (y: number): Point => [150, y - 72], wayPrice: (y: number): Point => [150, y - 20], wayWeeks: (y: number, w: number): Point => [480 + w * 76 + 30, y + 9],
  priceAnchor: 'start' as 'start' | 'end', weeksAnchor: 'start' as 'start' | 'end',
  picked: [100, 360, 1400, 176] as Box, pick: [1400, 418] as Point,
  hub: [800, 250] as Point, channel: (c: number): Point => [290 + c * 340, 466], crowdTop: 110, crowdGap: 58, crowdScale: 1.25,
  thread: (x: number, y: number) => `M800 296C800 ${(296 + y) / 2 + 20} ${x} ${(296 + y) / 2 - 20} ${x} ${y}`,
  agent: [300, 345] as Point, person: [1300, 345] as Point, wire: 'M372 345H1228', asked: [1130, 345] as Point, big: [1080, 345] as Point,
  wall: (i: number): Point => [800 + spread(i, 6, 190), 620],
  tom: [590, 372] as Point, guest: [1010, 372] as Point, tile: [396, 320] as Point, checks: [392, 566, 816, 60] as Box,
  hireUp: -130, card: [480, 505, 640, 150] as Box,
  tray: (n: number): Point => [800 + spread(n - 1, 19, 46), 728],
  plot: { w: 1600, h: 900, left: 170, right: 1130, top: 200, bottom: 700, text: 30 } as Plot,
  source: (i: number): Point => [1184, 224 + i * 110], sourceWidth: 336, weekLabel: 742,
  station: (i: number): Point => [800 + spread(Math.min(i, 8), 9, 120), 834], back: 778,
}
const TALL: typeof WIDE = {
  w: 780, h: 1560, mid: 390, title: 180, fs: 62,
  people: [96, 690], weekly: (w) => 176 + w * 29.5, orders: (n) => 1230 - n * 18, stackScale: 2.3, ahead: 470,
  say: -205, sayDown: 315,
  end: (n) => [390 + spread(n % 4, 4, 165), 660 + Math.floor(n / 4) * 165], endScale: 3.6, logo: [390, 380, 130],
  speaker: [390, 520], bubble: [40, 606, 700, 210], tail: 'M372 606L390 584L408 606',
  team: (i) => [390 + spread(i, 6, 100), 400],
  gap: (n) => [390 + spread(n % 5, 5, 120), 580 + Math.floor(n / 5) * 130], gapScale: 2.1,
  row: (r) => 585 + r * 310, week: (w) => 60 + w * 58, markScale: 0.84, stack: 26,
  wayName: (y) => [60, y - 188], wayPrice: (y) => [720, y - 188], wayWeeks: (y, w) => [60 + w * 58 + 11, y + 46],
  priceAnchor: 'end', weeksAnchor: 'end',
  picked: [30, 651, 720, 306], pick: [640, 800],
  hub: [390, 340], channel: (c) => [210 + (c % 2) * 360, 560 + Math.floor(c / 2) * 420], crowdTop: 115, crowdGap: 62, crowdScale: 1.3,
  thread: (x, y) => (y < 600 ? `M390 386C390 ${(386 + y) / 2 + 20} ${x} ${(386 + y) / 2 - 20} ${x} ${y}` : `M390 386V${y - 120}C390 ${y - 40} ${x} ${y - 80} ${x} ${y}`),
  agent: [390, 370], person: [390, 900], wire: 'M390 442V828', asked: [390, 740], big: [390, 700],
  wall: (i) => [390 + spread(i % 3, 3, 200), 1080 + Math.floor(i / 3) * 140],
  tom: [390, 450], guest: [390, 800], tile: [640, 320], checks: [40, 990, 700, 60],
  hireUp: -110, card: [50, 1020, 680, 160],
  tray: (n) => (n < 11 ? [390 + spread(n - 1, 10, 64), 1250] : [390 + spread(n - 11, 9, 64), 1306]),
  plot: { w: 780, h: 1560, left: 130, right: 750, top: 330, bottom: 850, text: 34 },
  source: (i) => [60, 970 + i * 80], sourceWidth: 660, weekLabel: 892,
  station: (i) => [390 + spread(Math.min(i, 8), 9, 78), 1440], back: 1384,
}
const columns = (count: number) => (count > 6 ? 5 : count > 2 ? 3 : count)

/** Where person `i` is and what they are by now: the same 26 people run through the whole story. */
function person(i: number, step: number, beat: number, g: typeof WIDE): Spot {
  const level = g.orders((i + 0.5) * EARLY.per_person) + 2
  if (i < TEAM) {
    const [x, y] = g.team(i)
    if (step === 0) return { x: g.people[0], y: level, s: g.stackScale, look: 'team' }
    if (step === 1) return beat ? { x, y: y + g.sayDown, s: g.gapScale, look: 'team', wait: i * 40 } : { x: g.people[0], y: level, s: g.stackScale, look: 'team', o: 0 }
    if (step === 7) return { x, y: y + (beat >= 4 ? 0 : g.hireUp), s: g.gapScale, look: 'team' }
    return { x, y, s: 1, look: 'team', o: 0 }
  }
  const n = i - TEAM
  const [channel, week] = PEOPLE[n]
  const [tx, ty] = g.tray(n)
  if (step === 0) { const on = n < 2 && beat >= n + 2; return { x: g.people[1], y: level - 4, s: g.stackScale, look: on ? 'gap' : 'team', o: on ? 1 : 0 } }
  if (step === 1) {
    if (beat < 2) return { x: g.mid - 120, y: g.bubble[1] + g.bubble[3] / 2 + (beat ? g.say : 0), s: 0.2, look: 'gap', o: 0 }
    const [x, y] = g.gap(n)
    return { x, y: y + g.sayDown, s: g.gapScale, look: 'gap', wait: n * 45 }
  }
  if (step === 9) { const [x, y] = g.end(n); return { x, y, s: g.endScale, look: 'hired', wait: n * 20 } }
  if (step <= 3) {
    const k = PEOPLE.slice(0, n).filter((p) => p[1] === week).length
    return { x: g.week(week), y: g.row(1) - 3 - 13 * g.markScale - k * g.stack, s: g.markScale, look: 'gap', wait: step === 2 ? n * 25 : 0 }
  }
  if (step === 4) {
    const count = COUNT(channel), cols = columns(count), row = Math.floor(NTH[n] / cols)
    const [x, y] = g.channel(CHANNELS.findIndex((c) => c.key === channel))
    return { x: x + spread(NTH[n] % cols, cols, g.crowdGap), y: y + g.crowdTop + row * g.crowdGap, s: g.crowdScale, look: beat >= 2 ? 'found' : 'gap', wait: beat >= 2 ? NTH[n] * 110 : n * 20 }
  }
  if (step === 5) return { x: tx, y: ty, s: 1, look: 'found', o: 0 }
  if (step === 6) {
    if (n === 0) return { x: g.guest[0], y: g.guest[1] + g.tile[1] / 2 - 13.9 * 7.4, s: 7.4, look: beat >= 5 ? 'talked' : 'found' }
    return { x: tx, y: ty, s: 1, look: beat >= 5 ? 'talked' : 'found', wait: beat >= 5 ? n * 60 : 0 }
  }
  if (step === 7) {
    const [x, y] = g.gap(n)
    if (beat >= (n === 0 ? 2 : 3)) return { x, y: y + (beat >= 4 ? 0 : g.hireUp), s: g.gapScale, look: 'hired', wait: beat === 3 ? n * 90 : 0 }
    if (n === 0) return { x: g.card[0] + 74, y: g.card[1] + g.card[3] / 2 + 2, s: 2.8, look: 'talked' }
    return { x: tx, y: ty, s: 1, look: 'talked' }
  }
  return { x: weekX(g.plot, FRAMES[0].plan.weeks), y: eurY(g.plot, FRAMES[0].plan.eur), s: 0.5, look: 'hired', o: beat ? 0 : 1, wait: beat ? 0 : n * 12 }
}

const line = (values: number[], from: number, g: typeof WIDE) => values.map((v, i) => `${i ? 'L' : 'M'}${g.weekly(from + i).toFixed(1)} ${g.orders(v).toFixed(1)}`).join('')
/** The forecast's margin, opening from the last known week. */
function band(g: typeof WIDE) {
  const edge = (side: number) => EARLY.said.map((p, i) => `L${g.weekly(EARLY.known + i).toFixed(1)} ${g.orders(p.jobs + side * p.margin).toFixed(1)}`)
  return `M${g.weekly(EARLY.known - 1)} ${g.orders(EARLY.came[EARLY.known - 1])}${edge(1).join('')}${edge(-1).reverse().join('')}Z`
}
/** Where the forecast line passes what the team can handle. */
function crossing(g: typeof WIDE) {
  const b = EARLY.warned - 1, before = EARLY.said[b - 1].jobs, after = EARLY.said[b].jobs
  return g.weekly(EARLY.known + b - 1 + (EARLY.handles - before) / (after - before))
}

const at = (x: number, y: number, s = 1): CSSProperties => ({ transform: `translate(${x}px, ${y}px) scale(${s})` })

/** What belongs to one step. It leaves into that step's mark on the line below. */
function Scene({ of, step, g, children }: { of: number; step: number; g: typeof WIDE; children: ReactNode }) {
  const [x, y] = g.station(of)
  return (
    <g className="story-scene" data-on={of === step || undefined} aria-hidden={of !== step} style={of < step ? at(x * 0.94, y * 0.94, 0.06) : at(0, 0)}>
      {children}
    </g>
  )
}

function Show({ when, at: [x, y], from, wait = 0, children }: { when: boolean; at: Point; from?: Point; wait?: number; children: ReactNode }) {
  const [a, b] = when || !from ? [x, y] : from
  return <g className="story-show" data-on={when || undefined} style={{ ...at(a, b), transitionDelay: when ? `${wait}ms` : '0ms' }}>{children}</g>
}

function Glyph({ look }: { look: string }) {
  return <g className="story-person" data-look={look}><circle cy={-8} r={6.5} /><path d="M-12 13a12 12 0 0 1 24 0z" /></g>
}

/** Who acts: a blue person or a violet agent, in every step and on the line below. */
function Who({ human, r }: { human?: boolean; r: number }) {
  const Icon = human ? User : Sparkles, size = r * 1.06
  return <g className="story-who" data-human={human || undefined}><circle r={r} /><Icon x={-size / 2} y={-size / 2} width={size} height={size} strokeWidth={1.9} /></g>
}

/** What the closing picture shows on each person: first all riders, then any job. */
function Role({ n, on, mixed }: { n: number; on: boolean; mixed: boolean }) {
  const Icon = ROLES[(n * 3 + Math.floor(n / 10)) % ROLES.length], place = { x: -4.5, y: 2.6, width: 9, height: 9, strokeWidth: 2.4 }
  const wait = { transitionDelay: mixed ? `${200 + n * 70}ms` : '0ms' }
  return <g className="story-role"><g data-on={(on && !mixed) || undefined} style={wait}><Bike {...place} /></g><g data-on={mixed || undefined} style={wait}><Icon {...place} /></g></g>
}

function Mark({ human, r = 17 }: { human: boolean; r?: number }) {
  return <g className="story-yes" data-human={human || undefined}><circle r={r} /><Check x={-r * 0.62} y={-r * 0.62} width={r * 1.24} height={r * 1.24} strokeWidth={3.4} /></g>
}

function Ad({ eur, yes, big }: { eur: string; yes?: 'person' | 'agent'; big?: boolean }) {
  const s = big ? 1.75 : 1
  return (
    <g className="story-ad" data-yes={yes}>
      <rect x={-72 * s} y={-50 * s} width={144 * s} height={100 * s} rx={14} />
      <Megaphone x={-15 * s} y={-34 * s} width={30 * s} height={30 * s} strokeWidth={1.75} />
      <text y={31 * s} style={{ fontSize: 28 * s }}>{eur}</text>
      {yes && <g transform={`translate(${72 * s} ${-50 * s})`}><Mark human={yes === 'person'} /></g>}
    </g>
  )
}

function Typed({ on, still }: { on: boolean; still: boolean }) {
  const [n, setN] = useState(0)
  useEffect(() => {
    if (!on) return
    setN(0)
    const t = setInterval(() => setN((v) => Math.min(SENTENCE.length, v + 1)), 50)
    return () => clearInterval(t)
  }, [on])
  const shown = still || !on ? SENTENCE.length : n
  return <>{SENTENCE.slice(0, shown)}<span style={{ opacity: 0 }}>{SENTENCE.slice(shown)}</span></>
}

export default function StoryStage({ step, beat, tall, still, onJump }: { step: number; beat: number; tall: boolean; still: boolean; onJump: (i: number) => void }) {
  const g = tall ? TALL : WIDE
  /** How far step `of` has got: a step that is over keeps its last picture while it leaves, a coming one waits at its first. */
  const beatOf = (of: number) => (of === step ? beat : of < step ? 99 : 0)
  const last = MARKS - 1, closing = step > last
  const [bx, by, bw, bh] = g.bubble
  const [cx, cy, cw, ch] = g.card
  const [px, py, pw, ph] = g.picked
  const [tw, th] = g.tile
  const [kx, ky, kw, kh] = g.checks
  const first = g.station(0), end = g.station(last), here = g.station(step), ways = g.station(2)
  const hire: Point = [cx + cw - 111, cy + ch / 2]
  const hand: Point | null = step === 3 ? g.pick : step === 7 && beat < 4 ? [hire[0] + 30, hire[1] + 12] : null
  const pressed = (step === 3 && beat >= 1) || (step === 7 && beat >= 1)
  const home = g.station(step >= 5 ? 7 : 3)
  const frame = step === last ? Math.min(FRAMES.length - 1, beat - 1) : -1
  const today = g.weekly(EARLY.known - 1), cross = crossing(g)
  const learned = closing ? FRAMES.length - 1 : Math.max(0, frame), seen = FRAMES[learned]

  return (
    <>
      <StoryGraph frame={frame} plot={g.plot} still={still} />
      <svg className="story-stage" viewBox={`0 0 ${g.w} ${g.h}`} role="img" aria-label={STEPS[step].title}>
        {STEPS.map((s, i) => (
          <text key={i} className="story-title" data-on={i === step || undefined} x={g.mid} y={g.title} style={{ fontSize: tall ? Math.min(g.fs, (720 / s.title.length) * 1.95) : g.fs }}>{s.title}</text>
        ))}

        <g className="story-line" data-off={closing || undefined}>
          <path d={`M${first[0]} ${first[1]}H${end[0]}`} />
          <path className="story-line__done" d={`M${first[0]} ${first[1]}H${end[0]}`} pathLength={1} style={{ strokeDashoffset: 1 - (here[0] - first[0]) / (end[0] - first[0]) }} />
          <path className="story-back" data-on={(step === last && beat >= 8) || undefined} pathLength={1} d={`M${end[0]} ${end[1] - 26}C${end[0]} ${g.back} ${end[0]} ${g.back} ${end[0] - 46} ${g.back}H${ways[0] + 46}C${ways[0]} ${g.back} ${ways[0]} ${g.back} ${ways[0]} ${ways[1] - 26}`} />
          <path className="story-back__tip" data-on={(step === last && beat >= 8) || undefined} d={`M${ways[0] - 9} ${ways[1] - 37}L${ways[0]} ${ways[1] - 26}L${ways[0] + 9} ${ways[1] - 37}`} />
        </g>

        <Scene of={0} step={step} g={g}>
          <path className="story-axis" d={`M${g.people[0] - 40} ${g.orders(0)}H${g.people[1] + 40}`} />
          <path className="story-limit" d={`M${g.people[0] + 46} ${g.orders(EARLY.handles)}H${g.people[1] + 40}`} />
          <path className="story-band" data-on={beatOf(0) >= 1 || undefined} d={band(g)} />
          <path className="story-orders" data-on pathLength={1} d={line(EARLY.came.slice(0, EARLY.known), 0, g)} />
          <path className="story-said" data-on={beatOf(0) >= 1 || undefined} d={line([EARLY.came[EARLY.known - 1], ...EARLY.said.map((p) => p.jobs)], EARLY.known - 1, g)} />
          <path className="story-orders" data-on={beatOf(0) >= 3 || undefined} pathLength={1} d={line(EARLY.came.slice(EARLY.known - 1), EARLY.known - 1, g)} />
          <g className="story-fade" data-on={beatOf(0) >= 2 || undefined}>
            <path className="story-span" d={`M${today} ${g.ahead - 12}v24M${today} ${g.ahead}H${cross}M${cross} ${g.ahead - 12}v24`} />
            <path className="story-drop" d={`M${today} ${g.ahead + 20}V${g.orders(EARLY.came[EARLY.known - 1]) - 14}M${cross} ${g.ahead + 20}V${g.orders(EARLY.handles) - 18}`} />
            <text className="story-name story-name--mid" x={(today + cross) / 2} y={g.ahead - 26}>{EARLY.warned} weeks</text>
            <circle className="story-cross" cx={cross} cy={g.orders(EARLY.handles)} r={11} />
          </g>
          <circle className="story-today" cx={today} cy={g.orders(EARLY.came[EARLY.known - 1])} r={9} />
        </Scene>

        <Scene of={1} step={step} g={g}>
          <g className="story-mover" style={at(0, step <= 1 && beatOf(1) === 0 ? 0 : g.say)}>
            <g style={at(...g.speaker)}><Who human r={50} /></g>
            <rect className="story-box" x={bx} y={by} width={bw} height={bh} rx={24} />
            <path className="story-box story-box--tail" d={g.tail} />
            <foreignObject x={bx + 36} y={by} width={bw - 60} height={bh}><p className="story-typed"><span><Typed on={step === 1} still={still || beatOf(1) > 0} /></span></p></foreignObject>
          </g>
        </Scene>

        <rect className="story-picked" data-on={(step === 3 && beat >= 2) || undefined} x={px} y={py} width={pw} height={ph} rx={24} />
        <g className="story-ways" data-on={step === 2 || step === 3 || undefined}>
          {WAYS.map((w, r) => {
            const y = g.row(r), shown = step > 2 || (step === 2 && beat >= [2, 1, 3][r])
            const [nx, ny] = g.wayName(y), [ex, ey] = g.wayPrice(y), [wx, wy] = g.wayWeeks(y, w.duration)
            return (
              <g key={w.name} className="story-way" data-on={shown || undefined} data-dim={(step === 3 && beat >= 2 && r !== 1) || undefined}>
                <path d={`M${g.week(0)} ${y}H${g.week(w.duration) + 11}`} />
                <text x={nx} y={ny} style={{ fontSize: tall ? 38 : 30 }}>{w.name}</text>
                <text className="story-way__price" x={ex} y={ey} style={{ fontSize: 50, textAnchor: g.priceAnchor }}>{w.eur}</text>
                <text className="story-way__weeks" x={wx} y={wy} style={{ fontSize: tall ? 32 : 28, textAnchor: g.weeksAnchor }}>{w.duration} weeks</text>
                {r !== 1 && w.weeks.map((wk, n) => <g key={n} data-small style={at(g.week(wk), y - 3 - 13 * g.markScale - w.weeks.slice(0, n).filter((x) => x === wk).length * g.stack, g.markScale)}><Glyph look="gap" /></g>)}
              </g>
            )
          })}
        </g>

        <Scene of={4} step={step} g={g}>
          {CHANNELS.map((c, i) => {
            const [x, y] = g.channel(i), Icon = CHANNEL_ICONS[c.key], way = g.thread(x, y - 48), wait = { transitionDelay: beatOf(4) >= 1 ? `${i * 90}ms` : '0ms' }
            return (
              <g key={c.key}>
                <path className="story-thread" data-on={beatOf(4) >= 1 || undefined} pathLength={1} d={way} style={wait} />
                <g className="story-place" style={at(x, y)}><rect x={-138} y={-40} width={276} height={80} rx={40} /><Icon x={-108} y={-16} width={32} height={32} /><text x={-58} y={10} style={{ fontSize: 28 }}>{c.name}</text></g>
                <g className="story-ride" data-on={beatOf(4) >= 1 || undefined} style={{ offsetPath: `path("${way}")`, ...wait }}><Who r={23} /></g>
              </g>
            )
          })}
          <g style={at(...g.hub)}><Who r={46} /></g>
        </Scene>

        <Scene of={5} step={step} g={g}>
          <path className="story-wire" d={g.wire} />
          {ADS.map((ad, i) => {
            const asks = ad.by === 'person', on = beatOf(5) >= (asks ? i + 1 : 6)
            const there = asks && beatOf(5) === i + 1
            return <Show key={i} when={on} at={there ? g.asked : g.wall(i)} from={g.agent} wait={asks ? 0 : (i - 3) * 420}><Ad eur={ad.eur} yes={there ? undefined : ad.by} /></Show>
          })}
          <g style={at(...g.agent)}><Who r={60} /></g>
          <g style={at(...g.person)}><Who human r={60} /><circle className="story-calls" data-on={beatOf(5) >= 7 || undefined} r={60} /></g>
          <Show when={beatOf(5) >= 5} at={[g.agent[0] + 46, g.agent[1] - 46]} from={g.person}><Mark human r={24} /></Show>
          <Show when={beatOf(5) >= 7} at={g.big} from={g.agent}><Ad eur={BIG_AD} big /></Show>
        </Scene>

        <Scene of={6} step={step} g={g}>
          {[g.tom, g.guest].map(([x, y], i) => <rect key={i} className="story-box" x={x - tw / 2} y={y - th / 2} width={tw} height={th} rx={24} />)}
          <g style={at(g.tom[0], g.tom[1] - 18)}><Who r={64} /></g>
          <g className="story-voice" data-on={beatOf(6) >= 1 || undefined} style={at(g.tom[0], g.tom[1] + 96)}>{[18, 34, 50, 28, 50, 34, 18].map((h, i) => <rect key={i} x={spread(i, 7, 18) - 4} y={-h / 2} width={8} height={h} rx={4} style={{ animationDelay: `${i * -170}ms` }} />)}</g>
          <text className="story-name" x={g.tom[0] - tw / 2 + 28} y={g.tom[1] - th / 2 + 48}>Tom</text>
          <text className="story-name" x={g.guest[0] - tw / 2 + 28} y={g.guest[1] - th / 2 + 48}>{GUEST.name}</text>
          <g className="story-fade" data-on={beatOf(6) >= 5 || undefined}><text className="story-score" x={g.guest[0] + tw / 2 - 28} y={g.guest[1] - th / 2 + 48}>{GUEST.score}</text></g>
          <foreignObject x={kx} y={ky} width={kw} height={kh}>
            <div className="story-checks">{GUEST.checks.map((c, i) => <span key={c} data-on={beatOf(6) >= i + 2 || undefined}><Check size={30} strokeWidth={3} />{c}</span>)}</div>
          </foreignObject>
        </Scene>

        <Scene of={7} step={step} g={g}>
          <g className="story-fade" data-on={beatOf(7) < 4 || undefined}>
            {PEOPLE.map((_, n) => { const [x, y] = g.gap(n); return <g key={n} className="story-fade" data-on={beatOf(7) < (n ? 3 : 2) || undefined} style={{ ...at(x, y + g.hireUp, g.gapScale), transitionDelay: `${beatOf(7) >= 2 ? n * 90 + 420 : 0}ms` }}><Glyph look="gap" /></g> })}
            <rect className="story-box" x={cx} y={cy} width={cw} height={ch} rx={24} />
            <g className="story-fade" data-on={beatOf(7) >= 2 || undefined}>
              <g style={at(cx + 74, cy + ch / 2 + 2, 2.8)}><Glyph look="talked" /></g>
              <rect className="story-blank" x={cx + 132} y={cy + ch / 2 - 28} width={84} height={18} rx={9} />
              <rect className="story-blank" x={cx + 132} y={cy + ch / 2 + 12} width={56} height={18} rx={9} />
            </g>
            <g className="story-fade" data-on={beatOf(7) < 2 || undefined}>
              <text className="story-name story-name--big" x={cx + 132} y={cy + ch / 2 - 6}>{GUEST.name}</text>
              <text className="story-score" x={cx + 132} y={cy + ch / 2 + 36} style={{ textAnchor: 'start' }}>{GUEST.score}</text>
            </g>
            <g className="story-button" style={at(hire[0] - 156, hire[1])}><rect x={-65} y={-34} width={130} height={68} rx={14} /><text y={10}>Reject</text></g>
            <g className="story-button" data-primary data-on={(step === 7 && pressed) || undefined} style={at(...hire)}><rect x={-75} y={-34} width={150} height={68} rx={14} /><text y={10}>Hire</text></g>
          </g>
        </Scene>

        <g className="story-scene" data-on={frame >= 0 || undefined}>
          {EUR_TICKS.map((eur) => <text key={eur} className="story-tick" x={g.plot.left - 18} y={eurY(g.plot, eur) + 8} style={{ textAnchor: 'end' }}>€{eur.toLocaleString('en-US')}</text>)}
          {WEEK_TICKS.map((w, i) => <text key={w} className="story-tick" x={weekX(g.plot, w)} y={g.weekLabel}>{w}{(i === 0 || !tall) && ' weeks'}</text>)}
          {SOURCES.map((c, i) => {
            const [x, y] = g.source(i), Icon = SOURCE_ICONS[c.key], now = seen.channels.find((k) => k.key === c.key)!
            const talks = FRAMES.slice(0, learned + 1).filter((f) => f.channel === c.key)
            const just = frame > 0 && seen.channel === c.key
            return (
              <g key={c.key} className="story-source" style={at(x, y)}>
                <Icon x={0} y={-24} width={28} height={28} strokeWidth={1.75} />
                <text x={42} y={0}>{c.name}</text>
                <text className="story-source__eur" x={g.sourceWidth - 38} y={0}>€{now.eur.toLocaleString('en-US')}</text>
                <g transform={`translate(${g.sourceWidth - 13} -8)`}><Glyph look="team" /></g>
                <rect className="story-source__all" y={18} width={g.sourceWidth} height={10} rx={5} />
                <rect className="story-source__good" y={18} height={10} rx={5} style={{ width: (g.sourceWidth * now.quality) / 100, fill: `color-mix(in oklab, var(--ok) ${Math.round(goodness(now.quality) * 100)}%, var(--muted))` }} />
                {just && <rect key={frame} className="story-source__just" x={-18} y={-40} width={g.sourceWidth + 36} height={tall ? 78 : 112} rx={14} />}
                {talks.map((t, n) => <g key={n} className="story-talk" data-good={t.good || undefined} style={at(tall ? 290 + n * 34 : 11 + n * 30, tall ? -8 : 52)}><circle r={11} />{t.good ? <Check x={-7} y={-7} width={14} height={14} strokeWidth={4} /> : <X x={-7} y={-7} width={14} height={14} strokeWidth={4} />}</g>)}
              </g>
            )
          })}
        </g>

        {Array.from({ length: TEAM + MISSING }, (_, i) => {
          const p = person(i, step, beat, g)
          return <g key={i} className="story-mover" data-small={p.s < 0.9 || undefined} style={{ ...at(p.x, p.y, p.s), opacity: p.o ?? 1, transitionDelay: `${p.wait ?? 0}ms` }}><Glyph look={p.look} />{i >= TEAM && <Role n={i - TEAM} on={closing} mixed={closing && beat >= 2} />}</g>
        })}

        <g className="story-scene" data-on={(closing && beat >= 1) || undefined} style={{ ...at(g.logo[0] - (g.logo[2] * 208) / 128, g.logo[1] - g.logo[2] / 2), transition: 'opacity 700ms' }}><FindrLogo height={g.logo[2]} /></g>

        <g className="story-mover" style={{ ...at(...(hand ?? home), hand ? 1 : 0.2), opacity: hand ? 1 : 0 }}>
          {pressed && <circle key={`${step}-${beat}`} className="story-ripple" data-many={(step === 7 && beat === 3) || undefined} r={16} />}
          <g className="story-hand" key={`hand-${step}-${pressed}-${beat === 3}`} data-on={pressed || undefined} data-many={(step === 7 && beat === 3) || undefined}>
            <g transform="translate(42 66)"><Who human r={26} /></g>
            <path className="story-palm" transform="translate(-22 -5) scale(2.333)" d="M6 4a2 2 0 0 1 4 0v6.5l10 0a2 2 0 0 1 2 1V14a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34L4 16l2-1z" />
            <Pointer x={-22} y={-5} width={56} height={56} strokeWidth={1.4} />
          </g>
        </g>

        {STEPS.slice(0, MARKS).map((s, i) => {
          const r = s.human ? 24 : 13
          return (
            <g key={i} className="story-station" role="button" tabIndex={closing ? -1 : 0} data-off={closing || undefined} aria-label={`${i + 1}. ${s.title}`} aria-current={i === step ? 'step' : undefined}
              data-state={i < step ? 'done' : i === step ? 'now' : 'next'} style={at(...g.station(i))}
              onClick={(e) => { e.stopPropagation(); onJump(i) }}>
              <title>{`${s.title} (${i + 1})`}</title>
              <circle className="story-hit" r={38} />
              <circle className="story-now" r={r + 8} />
              <Who human={s.human} r={r} />
            </g>
          )
        })}
      </svg>
    </>
  )
}
