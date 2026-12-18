import { useEffect, useState } from 'react'
import { ArrowLeft, Play, Sparkles, X } from 'lucide-react'
import Chief from './Chief'
import ChiefHealth from './ChiefHealth'
import Figures from './Figures'
import LiveMap, { AGENTS } from './LiveMap'
import Lab from './Lab'
import Orb from './Orb'
import KioskBrand from '../../brand/KioskBrand'
import { useNarrow } from '../../theme'
import { useWorld } from '../../data/europe'
import { clock, eur, playDemo, useLive, type Overview } from './data'

function Clock() {
  const [now, setNow] = useState(new Date())
  useEffect(() => { const t = setInterval(() => setNow(new Date()), 15000); return () => clearInterval(t) }, [])
  return <span>{now.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })}, {now.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}</span>
}

/** Day mode: the situation for leadership, large and calm. Talking to an agent switches to night mode. */
export default function Kiosk() {
  const o = useLive<Overview>('overview')
  const narrow = useNarrow()
  const [talk, setTalk] = useState(false)
  useWorld()
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === 'Escape' && (talk ? setTalk(false) : (location.hash = '#organization'))
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [talk])
  if (!o) return <div className="kiosk mc kiosk--loading"><span className="hx-spinner" /></div>

  const platforms = o.platforms.slice(0, 6)
  const maxFound = Math.max(1, ...platforms.map((x) => x.found))
  const elsewhere = o.countries.filter((c) => c.country !== 'Singapore' && c.country !== 'Other')

  return (
    <div className="kiosk mc">
      <header className="kiosk__head">
        <a className="hx-btn" href="#organization"><ArrowLeft size={18} />Dashboard</a>
        <KioskBrand />
        <div>
          <h1><span className="neon">Field force recruiting</span></h1>
          <p className="hx-ink-2"><Clock />, every agent, in real time</p>
        </div>
        <span className="hx-spacer" />
        <a className="hx-btn" href="#organization/team">Team chat</a>
        <button className="hx-btn" onClick={() => playDemo().catch((e) => alert(`Demo did not start: ${e.message}`))} title="Plays 40 seconds of agent activity"><Play size={16} />Demo</button>
        <button className="hx-btn kiosk__talk" data-key="o" onClick={() => setTalk(true)}><Orb size={44} /><span><b>Agent 1on1</b><small>Talk to the lead agent</small></span></button>
      </header>

      <div className="kiosk__top">
      <ChiefHealth big />
      <Figures o={o} marked />
      </div>

      <div className="kiosk__grid">
        <section className="hx-panel kiosk__card kiosk__map">
          <h2><span>01</span>Where the agents are working<i className="kiosk__live" /></h2>
          <LiveMap big={!narrow} dark height="100%" start="europe" scrollZoom={narrow ? 'cooperative' : false} controls={narrow} />
          {elsewhere.length > 0 && (
            <ul className="kiosk__countries">
              {elsewhere.map((c) => <li key={c.country}><b>{c.country}</b><span>{c.regions} region{c.regions === 1 ? '' : 's'}</span><span>{c.missing} missing</span><span>{eur(c.approved_eur)}</span></li>)}
            </ul>
          )}
        </section>

        <section className="hx-panel kiosk__card">
          <h2><span>02</span>Platforms</h2>
          {platforms.length === 0 && <p className="hx-ink-2">No hits yet.</p>}
          <ul className="kiosk__bars">
            {platforms.map((x) => (
              <li key={x.platform}>
                <span>{x.platform}</span>
                <span className="bar"><i style={{ width: `${(100 * x.found) / maxFound}%` }} /></span>
                <span className="hx-num">{x.found} found{x.interviewed ? `, ${x.interviewed} interviewed` : ''}{x.hired ? `, ${x.hired} hired` : ''}</span>
              </li>
            ))}
          </ul>
          {o.platforms.length > platforms.length && <p className="kiosk__idle">{o.platforms.length - platforms.length} more platforms</p>}
        </section>

        <section className="hx-panel kiosk__card">
          <h2><span>03</span>Outreach lab</h2>
          <Lab tests={o.experiments} limit={2} />
        </section>

        <section className="hx-panel kiosk__card">
          <h2><span>04</span>Cost by agent</h2>
          <ul className="kiosk__bars">
            {Object.entries(o.spent_by_agent).map(([a, v]) => (
              <li key={a}>
                <span>{AGENTS[a]?.name ?? a}</span>
                <span className="bar"><i style={{ width: `${o.spent_eur ? (100 * v) / o.spent_eur : 0}%` }} /></span>
                <span className="hx-num">{eur(v)}</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="hx-panel kiosk__card">
          <h2><span>05</span>Just happened</h2>
          {o.open_decisions.length > 0 && (
            <button className="hx-btn kiosk__waiting" onClick={() => setTalk(true)}>
              <span className="hx-badge" data-tone="warning">Waiting for a decision</span>
              <b>{o.open_decisions[0].question}</b>
              <span className="hx-ink-2">{o.open_decisions.length > 1 ? `and ${o.open_decisions.length - 1} more` : 'Open the Agent 1on1'}</span>
            </button>
          )}
          <ul className="kiosk__feed">
            {o.latest.slice(0, 3).map((a, i) => (
              <li key={i}>
                <Sparkles size={16} />
                <span><b>{AGENTS[a.agent]?.name ?? a.agent}</b> {a.text}</span>
                <time>{clock(a.at)}</time>
              </li>
            ))}
          </ul>
        </section>
      </div>

      {talk && (
        <div className="kiosk__1on1 mc dark-mode-theme" role="dialog" aria-label="Agent 1on1">
          <header className="kiosk__head">
            <div>
              <h1 className="neon">Agent 1on1</h1>
              <p className="hx-ink-2">Get briefed by the Chief Agent and ask follow-ups, like in a board meeting.</p>
            </div>
            <span className="hx-spacer" />
            <button className="hx-btn hx-btn--lg" onClick={() => setTalk(false)}><X size={20} />Close</button>
          </header>
          <Chief audience="board" />
        </div>
      )}
    </div>
  )
}
