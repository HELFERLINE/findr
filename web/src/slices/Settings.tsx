import { Building2, Check, Globe, KeyRound, RotateCcw, Scale, TriangleAlert, Wand2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { euro, update, useItems, type Company } from '../api'
import { Badge, Page, Panel } from '../ui'
import { ActionError, errorText, postJson } from './useAction'
import './settings.css'

/** Settings: what setup chose, to change later. One panel per topic, one main button per panel. */

type KeyState = { id: string; label: string; what: string; set: boolean }
const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

const Saved = ({ on }: { on: boolean }) => (on ? <Badge tone="ok"><Check size={12} />Saved</Badge> : null)

function CompanyPanel() {
  const companies = useItems('companies')
  const c = companies[companies.length - 1]  // setup adds or updates the newest one
  const [f, setF] = useState<Record<string, string>>({})
  const [edited, setEdited] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (c) setF({ name: c.name, industry: c.industry, website: c.website, locations: c.locations.join(', '), wage_range: c.wage_range, offer: c.offer })
  }, [c?.id])  // eslint-disable-line react-hooks/exhaustive-deps
  if (!c) return <Panel title={<><Building2 size={16} /> Company</>}><a className="hx-btn hx-btn--primary" href="#/welcome"><Wand2 size={16} />Run setup</a></Panel>
  const field = (k: string, label: string, hint = '', wide = false) => (
    <label className={wide ? 'hx-field st-wide' : 'hx-field'} key={k}><span className="hx-label" title={hint}>{label}</span><input className="hx-input" value={f[k] ?? ''} onChange={(e) => { setF({ ...f, [k]: e.target.value }); setEdited(true); setSaved(false) }} /></label>
  )
  const save = async () => {
    setError('')
    try {
      await update('companies', c.id, { name: f.name, industry: f.industry, website: f.website, locations: list(f.locations ?? ''), wage_range: f.wage_range, offer: f.offer } as Partial<Company>)
      setEdited(false); setSaved(true)
    } catch (e) { setError(errorText(e)) }
  }
  return (
    <Panel title={<><Building2 size={16} /> Company</>} meta={<Saved on={saved} />} footer={<button className={edited ? 'hx-btn hx-btn--primary' : 'hx-btn'} onClick={save}>Save company</button>}>
      <div className="st-form">
        {field('name', 'Name')}
        {field('industry', 'Industry')}
        {field('website', 'Website')}
        {field('locations', 'Locations', 'Comma separated')}
        {field('wage_range', 'Pay', 'What you pay, e.g. €13–15/h', true)}
        {field('offer', 'Offer', 'What people get, in one line', true)}
      </div>
      <ActionError error={error} />
    </Panel>
  )
}

function RulesPanel() {
  const budgets = useItems('budgets')
  const mandates = useItems('mandates')
  const [eur, setEur] = useState<Record<string, string>>({})
  const [threshold, setThreshold] = useState('')
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')
  const save = async () => {
    setError('')
    try {
      const changed = Object.fromEntries(Object.entries(eur).filter(([, v]) => v !== ''))
      await postJson('/api/suche/onboarding-wizard/rules', { budgets: changed, ...(threshold ? { mandates: mandates.some((m) => m.active), threshold } : {}) })
      setEur({}); setThreshold(''); setSaved(true)
    } catch (e) { setError(errorText(e)) }
  }
  return (
    <Panel title={<><Scale size={16} /> Budgets and rules</>} meta={<Saved on={saved} />} footer={<button className={threshold || Object.values(eur).some(Boolean) ? 'hx-btn hx-btn--primary' : 'hx-btn'} onClick={save}>Save rules</button>}>
      <div className="st-scroll">
        <table className="hx-table">
          <thead><tr><th>Region</th><th title="Agents may spend this per month without asking">Monthly budget</th><th>Spent</th></tr></thead>
          <tbody>
            {budgets.map((b) => (
              <tr key={b.id}>
                <td>{b.region}</td>
                <td><input className="hx-input st-num" type="number" min={0} placeholder={String(b.monthly_eur)} value={eur[b.region] ?? ''} onChange={(e) => { setEur({ ...eur, [b.region]: e.target.value }); setSaved(false) }} aria-label={`Monthly budget ${b.region}`} /></td>
                <td>{euro(b.spent_eur)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <label className="hx-field"><span className="hx-label" title="Above this, agents always ask you">Approval threshold (€)</span><input className="hx-input st-num" type="number" min={0} placeholder="e.g. 200" value={threshold} onChange={(e) => { setThreshold(e.target.value); setSaved(false) }} /></label>
      <div className="st-list">
        <span className="hx-label">Mandates</span>
        {mandates.length === 0 && <span className="hx-ink-2">None yet. Findr suggests one after you agree a few times.</span>}
        {mandates.map((m) => (
          <label key={m.id} className="st-toggle" title={`${m.asked_by}: up to ${euro(m.max_eur)}, learned from ${m.learned_from} answers`}>
            <input type="checkbox" checked={m.active} onChange={(e) => update('mandates', m.id, { active: e.target.checked })} />
            <span>{m.topic}</span><span className="hx-spacer" /><span className="hx-ink-2">≤ {euro(m.max_eur)}</span>
          </label>
        ))}
      </div>
      <ActionError error={error} />
    </Panel>
  )
}

function KeysPanel() {
  const [keys, setKeys] = useState<KeyState[]>([])
  const [open, setOpen] = useState('')
  const [value, setValue] = useState('')
  const [error, setError] = useState('')
  const load = () => fetch('/api/suche/onboarding-wizard/keys').then((r) => r.json()).then((r) => setKeys(r.keys)).catch((e) => setError(errorText(e)))
  useEffect(() => { load() }, [])
  const set = async (id: string) => {
    setError('')
    try { await postJson('/api/suche/onboarding-wizard/keys', { id, value }); setOpen(''); setValue(''); load() } catch (e) { setError(errorText(e)) }
  }
  return (
    <Panel title={<><KeyRound size={16} /> Keys and access</>} meta={<a className="hx-btn hx-btn--sm hx-btn--ghost" href="#developers">Findr API keys</a>}>
      <div className="st-list">
        {keys.map((k) => (
          <div key={k.id} className="st-keyrow">
            <span title={k.what}>{k.label}</span>
            <span className="hx-spacer" />
            {open === k.id ? (
              <>
                <input className="hx-input" type="password" autoFocus placeholder="Paste key" value={value} onChange={(e) => setValue(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && set(k.id)} />
                <button className="hx-btn hx-btn--primary hx-btn--sm" onClick={() => set(k.id)}>Save</button>
              </>
            ) : (
              <>
                <Badge tone={k.set ? 'ok' : 'warning'}>{k.set ? 'Connected' : 'Not set'}</Badge>
                <button className="hx-btn hx-btn--ghost hx-btn--sm" onClick={() => { setOpen(k.id); setValue('') }}>{k.set ? 'Replace' : 'Set'}</button>
              </>
            )}
          </div>
        ))}
      </div>
      <ActionError error={error} />
    </Panel>
  )
}

function LanguagePanel() {
  const [notify, setNotify] = useState(localStorage.getItem('findr.notify') !== 'off')
  return (
    <Panel title={<><Globe size={16} /> Language and notifications</>}>
      <dl className="hx-kv">
        <dt>App</dt><dd>English</dd>
        <dt title="Agents write to each person in the language they used">Agents</dt><dd>Same as the person</dd>
      </dl>
      <label className="st-toggle">
        <input type="checkbox" checked={notify} onChange={(e) => { setNotify(e.target.checked); localStorage.setItem('findr.notify', e.target.checked ? 'on' : 'off') }} />
        <span>Show a note for new applications and decisions</span>
      </label>
    </Panel>
  )
}

function DangerPanel() {
  const [sure, setSure] = useState(false)
  const [busy, setBusy] = useState(false)
  const reset = async () => {
    if (!sure) { setSure(true); return }
    setBusy(true)
    await fetch('/api/reset', { method: 'POST' }).catch(() => null)
    location.hash = '#organization'
    location.reload()
  }
  return (
    <section className="hx-panel st-danger">
      <header className="hx-panel__header"><h2 className="hx-panel__title"><TriangleAlert size={16} /> Danger zone</h2></header>
      <div className="hx-panel__body st-keyrow">
        <span>Start over: delete everything and load the demo again.</span>
        <span className="hx-spacer" />
        <a className="hx-btn hx-btn--ghost" href="#/welcome"><Wand2 size={16} />Run setup again</a>
        <button className="hx-btn hx-btn--danger" disabled={busy} onBlur={() => setSure(false)} onClick={reset}><RotateCcw size={16} />{sure ? 'Click again to confirm' : 'Start over'}</button>
      </div>
    </section>
  )
}

export default function Settings() {
  return (
    <Page title="Settings">
      <div className="st-grid">
        <div className="hx-stack"><CompanyPanel /><RulesPanel /></div>
        <div className="hx-stack"><KeysPanel /><LanguagePanel /></div>
      </div>
      <DangerPanel />
    </Page>
  )
}
