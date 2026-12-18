import { useEffect, useState } from 'react'
import { Building2, CalendarPlus, Compass, Globe2, Inbox, MessagesSquare, LayoutDashboard, MessageCircle, Monitor, Pause, Play, Plus, Trash2, Wallet } from 'lucide-react'
import { useItems } from '../api'
import { Badge, FromAgent, Page, Panel } from '../ui'
import Entscheiden from './Entscheiden'
import { ActionError, useAction } from './useAction'
import Chief from './management/Chief'
import Future from './management/Future'
import Kiosk from './management/Kiosk'
import Expansion from './management/Expansion'
import TeamChat from './management/TeamChat'
import { AGENTS } from './management/LiveMap'
import OverviewTab from './management/Overview'
import Offices from './management/Offices'
import { addDirective, deleteDirective, eur, setBudget, updateDirective, useLive, type Directive, type Overview } from './management/data'
import './management/management.css'

// All of Management speaks the language of the Agent 1on1: technical, in the dark toxic green and yellow.
/** One line under the title: what the agents do here and where you decide. */
const LEAD: Record<string, string> = {
  overview: 'Agents find, contact and interview people. You approve money and hires.',
  decisions: 'Questions only you can answer. The agents wait for these.',
  future: 'Markets and roles you plan to staff later.',
  expansion: 'Where Findr runs today and which markets come next.',
  budget: 'What the agents may spend on their own, and what is spent.',
  team: 'One chat with all agents. Mention one with @.',
  directives: 'Standing rules every agent follows in each round.',
  chief: 'Ask the lead agent what is going on and why.',
}

const tabs = [
  { key: 'overview', name: 'Overview', icon: LayoutDashboard },
  { key: 'offices', name: 'Offices', icon: Building2 },
  { key: 'decisions', name: 'Decisions', icon: Inbox },
  { key: 'future', name: 'Future', icon: CalendarPlus },
  { key: 'expansion', name: 'Expansion', icon: Globe2 },
  { key: 'budget', name: 'Budget', icon: Wallet },
  { key: 'team', name: 'Team chat', icon: MessagesSquare },
  { key: 'directives', name: 'Directives', icon: Compass },
  { key: 'chief', name: 'Chief Agent', icon: MessageCircle },
] as const
type Tab = (typeof tabs)[number]['key']

/** The tab in `#organization/<tab>[/<id>]`; `#management…` is redirected here by the App. */
const tabOf = (hash: string) => tabs.find((t) => hash.split('/')[1] === t.key)?.key

/** Organization: control room for operators. `#organization/kiosk` shows the situation for leadership in full screen. */
export default function Management() {
  const hash = location.hash
  const kiosk = hash.startsWith('#organization/kiosk') || hash.startsWith('#management/kiosk')
  const [tab, setTab] = useState<Tab>(tabOf(hash) ?? 'overview')
  useEffect(() => { const t = tabOf(hash); if (t) setTab(t) }, [hash])
  const o = useLive<Overview>('overview')
  const decisions = useItems('decisions')
  if (kiosk) return <Kiosk />

  const open = decisions.filter((d) => d.chosen === null)
  const counts: Partial<Record<Tab, number>> = { decisions: open.length, directives: o?.directives.length, future: o?.plans.length }
  const go = (t: Tab) => { setTab(t); history.replaceState(null, '', `#organization/${t}`) }

  if (tab === 'offices') return <div className="mg mc"><Offices region={(() => { try { return decodeURIComponent(hash.split('/')[2] ?? '') } catch { return '' } })()} /></div>
  return (
    <div className="mg mc">
      <Page
        title={tab === 'overview' ? 'Dashboard' : tabs.find((t) => t.key === tab)!.name}
        meta={<span className="hx-ink-2">{LEAD[tab]}</span>}
        actions={<a className="hx-btn" data-key="v" href="#organization/kiosk"><Monitor size={16} />Leadership kiosk</a>}
      >
        <nav className="mg-tabs" role="tablist">
          {tabs.map((t) => (
            <button key={t.key} role="tab" aria-selected={tab === t.key} onClick={() => go(t.key)}>
              <t.icon size={16} />{t.name}{counts[t.key] ? <span className={`hx-count${t.key === 'decisions' ? ' hx-count--accent' : ''}`}>{counts[t.key]}</span> : null}
            </button>
          ))}
        </nav>
        {tab === 'overview' && <OverviewTab o={o} />}
        {tab === 'decisions' && <div className="mg-decisions"><Entscheiden /></div>}
        {tab === 'team' && <div className="hx-panel mg-team"><TeamChat /></div>}
        {tab === 'directives' && <Directives />}
        {tab === 'future' && <Future />}
        {tab === 'expansion' && <Expansion />}
        {tab === 'budget' && <Budget o={o} />}
        {tab === 'chief' && <div className="hx-panel mg-chat"><Chief audience="operator" /></div>}
      </Page>
    </div>
  )
}

function Directives() {
  const list = useLive<Directive[]>('directives') ?? []
  const [text, setText] = useState('')
  const [region, setRegion] = useState('')
  const [role, setRole] = useState('')
  const act = useAction()
  return (
    <div className="two">
      <div className="hx-stack">
        <Panel title="New directive for the agents">
          <FromAgent>Every agent reads these directives before it searches, writes to anyone or spends money.</FromAgent>
          <form className="hx-stack" onSubmit={(e) => { e.preventDefault(); act.run('add', () => addDirective({ text, region, role }).then(() => { setText(''); setRegion(''); setRole('') })) }}>
            <label className="hx-field"><span className="hx-label">What should the agents do or avoid?</span>
              <textarea data-key="e" className="hx-textarea" rows={3} required value={text} onChange={(e) => setText(e.target.value)} placeholder="For example: only people with their own car. Never contact temp agencies." />
            </label>
            <div className="mg-pair">
              <label className="hx-field"><span className="hx-label">Region <span className="hx-label__optional">optional</span></span><input className="hx-input" value={region} onChange={(e) => setRegion(e.target.value)} placeholder="All regions" /></label>
              <label className="hx-field"><span className="hx-label">Role <span className="hx-label__optional">optional</span></span><input className="hx-input" value={role} onChange={(e) => setRole(e.target.value)} placeholder="All roles" /></label>
            </div>
            <div className="hx-row"><ActionError error={act.error} /><span className="hx-spacer" /><button className="hx-btn hx-btn--primary" disabled={act.busy === 'add'}>{act.busy === 'add' ? <span className="hx-spinner" /> : <Plus size={16} />}Add directive</button></div>
          </form>
        </Panel>
      </div>
      <Panel title="Directives in force" meta={<span className="hx-count">{list.length}</span>}>
        {list.length === 0 && <p className="hx-ink-2">No directives yet. The agents follow their defaults.</p>}
        <ul className="mg-list">
          {list.toReversed().map((d) => (
            <li key={d.id} data-off={!d.active || undefined}>
              <span className="hx-cell-lines"><span>{d.text}</span><span className="hx-cell-sub">{[d.region || 'All regions', d.role || 'all roles'].join(', ')}</span></span>
              <span className="hx-spacer" />
              {!d.active && <Badge tone="">Paused</Badge>}
              <button className="hx-btn hx-btn--sm hx-btn--ghost" onClick={() => act.run(d.id, () => updateDirective(d.id, { active: !d.active }))}>{d.active ? <><Pause size={14} />Pause</> : <><Play size={14} />Resume</>}</button>
              <button className="hx-btn hx-btn--sm hx-btn--danger-ghost" aria-label="Delete directive" onClick={() => act.run(d.id, () => deleteDirective(d.id))}><Trash2 size={14} /></button>
            </li>
          ))}
        </ul>
      </Panel>
    </div>
  )
}

function Budget({ o }: { o: Overview | null }) {
  const [region, setRegion] = useState('')
  const [amount, setAmount] = useState('')
  const act = useAction()
  if (!o) return <span className="hx-spinner" />
  return (
    <div className="two">
      <div className="hx-panel clip">
        <table className="hx-table">
          <thead><tr><th>Region</th><th className="hx-num">Hiring budget approved</th><th className="hx-num">Monthly budget</th><th /></tr></thead>
          <tbody>
            {o.regions.map((r) => (
              <tr key={r.region}>
                <td><span className="hx-cell-lines"><span className="strong">{r.region}</span><span className="hx-cell-sub">{r.country}</span></span></td>
                <td className="hx-num">{eur(r.approved_eur)}</td>
                <td className="hx-num">{r.limit_eur != null ? eur(r.limit_eur) : <span className="hx-muted">not set</span>}</td>
                <td className="hx-num"><button className="hx-btn hx-btn--sm hx-btn--ghost" onClick={() => { setRegion(r.region); setAmount(String(r.limit_eur ?? '')) }}>Change</button></td>
              </tr>
            ))}
          </tbody>
          <tfoot><tr><td className="strong">Total</td><td className="hx-num strong">{eur(o.approved_eur)}</td><td className="hx-num strong">{eur(o.limit_eur)}</td><td /></tr></tfoot>
        </table>
      </div>
      <div className="hx-stack">
        <Panel title="Set monthly budget">
          <FromAgent>This is what an agent may spend per month in a region without asking, for sourcing and signals. Anything above, especially paid job ads, comes to you as a decision.</FromAgent>
          <form className="hx-stack" onSubmit={(e) => { e.preventDefault(); act.run('budget', () => setBudget({ region, monthly_eur: Number(amount) }).then(() => { setRegion(''); setAmount('') })) }}>
            <label className="hx-field"><span className="hx-label">Region</span><input data-key="e" className="hx-input" required value={region} onChange={(e) => setRegion(e.target.value)} placeholder="For example London" /></label>
            <label className="hx-field"><span className="hx-label">Euro per month</span><input className="hx-input" required type="number" min={0} step={50} value={amount} onChange={(e) => setAmount(e.target.value)} /></label>
            <div className="hx-row"><ActionError error={act.error} /><span className="hx-spacer" /><button className="hx-btn hx-btn--primary" disabled={act.busy === 'budget'}>{act.busy === 'budget' ? <span className="hx-spinner" /> : <Wallet size={16} />}Set budget</button></div>
          </form>
        </Panel>
        <Panel title="Spent" meta={<b>{eur(o.spent_eur)}</b>}>
          {Object.entries(o.spent_by_agent).map(([a, v]) => <div key={a} className="hx-row"><span>{AGENTS[a]?.name ?? a}</span><span className="hx-spacer" /><span className="hx-num">{eur(v)}</span></div>)}
        </Panel>
      </div>
    </div>
  )
}
