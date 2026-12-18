import { Briefcase, ChevronRight, Copy, Database, ExternalLink, IdCard, Mail, Plug, RefreshCw, Send, Table2, Terminal, Users, Wrench } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { update, useItems, type Connection, type Email, type Hook, type Staff } from '../api'
import notionLogo from '../platforms/notion.svg'
import slackLogo from '../platforms/slack.svg'
import { Badge, Page, Panel } from '../ui'
import { mcpTools } from './SucheHub'
import SourceRules from './SucheSources'
import { ActionError, postJson, useAction } from './useAction'
import ConnectedAgents, { useOutsideAgents } from './ConnectedAgents'
import './integrations.css'

/** Integrations: on the left what a company can connect, on the right the one it picked. Secrets go in, never come back out. */

type Field = { key: string; label: string; example?: string; secret?: boolean }
type Preset = { name: string; how: string; template: string }

const ORIGIN = location.origin
const API_HOST = `${location.protocol}//${location.hostname}:8000`
const clock = (ts: number | null) => (ts ? new Date(ts * 1000).toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : 'never')

const INBOUND_SAMPLES: Record<string, unknown> = {
  typeform_application: { form_response: { answers: [{ text: 'Lena Gruber' }, { email: 'lena.gruber@example.org' }, { text: 'Singapore' }, { text: 'I am 22, have an e-bike and can work evenings and weekends.' }] } },
  unity_staff: { employee: { first_name: 'Jonas', last_name: 'Weber', email: 'jonas.weber@example.org', location: 'Singapore', position: 'Food-Rider', state: 'active' } },
}

function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button className="hx-btn hx-btn--ghost hx-btn--sm" onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500) })}>
      <Copy size={14} />{done ? 'Copied' : label}
    </button>
  )
}

const Code = ({ children }: { children: string }) => (
  <code style={{ display: 'block', whiteSpace: 'pre-wrap', wordBreak: 'break-all', padding: 'var(--sp-2)', background: 'var(--hover)', borderRadius: 'var(--r-md)', fontSize: 'var(--fs-sm)' }}>{children}</code>
)


function Automations() {
  const hooks = useItems('hooks')
  const deliveries = useItems('hook_deliveries')
  const inbound = useItems('inbound_hooks')
  const workflows = useItems('workflows')
  const [presets, setPresets] = useState<Record<string, Preset>>({})
  const [events, setEvents] = useState<string[]>([])
  const [sample, setSample] = useState('')
  const [form, setForm] = useState({ preset: 'zapier', url: '', event: 'candidate.hired' })
  const [result, setResult] = useState('')
  const action = useAction()
  useEffect(() => {
    fetch('/api/suche/hooks/presets').then((r) => r.json()).then(setPresets).catch(() => setPresets({}))
    fetch('/api/suche/hooks/events').then((r) => r.json()).then(setEvents).catch(() => setEvents([]))
  }, [])
  useEffect(() => {
    fetch(`/api/suche/hooks/sample/${form.event}`).then((r) => r.json()).then((s) => setSample(JSON.stringify(s[0] ?? s, null, 2))).catch(() => setSample(''))
  }, [form.event])
  const create = () => action.run('create', async () => {
    const p = presets[form.preset]
    const h = (await postJson('/api/suche/hooks', { url: form.url, preset: form.preset, events: [form.event], name: `${p?.name ?? form.preset}: ${form.event}`, payload_template: p?.template ?? '' })) as Hook
    setResult(`Hook created for ${h.events.join(', ')}`)
    setForm({ ...form, url: '' })
  })
  return (
    <div className="hx-stack">
      <div className="two">
        <Panel title="Send events to Zapier, Make, n8n, Slack, Teams" meta={<button className="hx-btn hx-btn--sm" disabled={action.busy !== null}
          onClick={() => action.run('demo', async () => { await postJson('/api/suche/hooks/demo', {}); setResult('Demo hooks, inbound mappings and workflows are set up') })}>
          {action.busy === 'demo' ? <span className="hx-spinner" /> : null}Set up demo automations</button>}>
          <form className="hx-stack" onSubmit={(e) => { e.preventDefault(); create() }}>
            <label className="hx-field"><span className="hx-label">Tool</span>
              <select className="hx-select" value={form.preset} onChange={(e) => setForm({ ...form, preset: e.target.value })}>
                {Object.entries(presets).map(([k, p]) => <option key={k} value={k}>{p.name}</option>)}</select></label>
            {presets[form.preset] && <p className="hx-cell-sub">{presets[form.preset].how}</p>}
            <label className="hx-field"><span className="hx-label">Target URL</span>
              <input className="hx-input" required value={form.url} placeholder="https://hooks.zapier.com/hooks/catch/…" onChange={(e) => setForm({ ...form, url: e.target.value })} /></label>
            <label className="hx-field"><span className="hx-label">Event</span>
              <select className="hx-select" value={form.event} onChange={(e) => setForm({ ...form, event: e.target.value })}>
                {events.map((e) => <option key={e} value={e}>{e}</option>)}</select></label>
            <button className="hx-btn hx-btn--ghost hx-btn--sm self-start" disabled={action.busy !== null}>
              {action.busy === 'create' ? <span className="hx-spinner" /> : <Send size={14} />}Create hook</button>
          </form>
          <ActionError error={action.error} />
          {result && <p className="hx-cell-sub">{result}</p>}
          {hooks.map((h) => (
            <div key={h.id} className="hx-row"><span className="hx-cell-lines"><span className="strong">{h.name || h.preset}</span><span className="hx-cell-sub">{h.events.join(', ')} → {h.url.slice(0, 60)}</span></span>
              <span className="hx-spacer" /><Badge tone={h.active ? 'ok' : ''}>{h.active ? 'active' : 'off'}</Badge>
              <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={action.busy !== null}
                onClick={() => action.run(h.id, async () => { const t = (await postJson(`/api/suche/hooks/${h.id}/test`, {}, 30000)) as { status?: string; http_code?: number }; setResult(`Test event: ${t.status} ${t.http_code ?? ''}`) })}>
                {action.busy === h.id ? <span className="hx-spinner" /> : null}Send test event</button></div>
          ))}
        </Panel>
        <Panel title="Delivery log" meta={<span className="hx-count">{deliveries.length}</span>}>
          {deliveries.length === 0 && <p className="hx-ink-2">No deliveries yet. Create a hook and send a test event.</p>}
          {deliveries.slice(-10).reverse().map((d) => (
            <div key={d.id} className="hx-row"><Badge tone={d.status === 'ok' ? 'ok' : 'critical'}>{d.status}</Badge>
              <span className="hx-cell-lines"><span>{d.event} → {hooks.find((h) => h.id === d.hook_id)?.name ?? d.hook_id}</span>
                <span className="hx-cell-sub">{clock(d.at)}, HTTP {d.http_code ?? '–'}, {d.ms} ms{d.attempts > 1 ? `, ${d.attempts} attempts` : ''}{d.error ? `, ${d.error}` : ''}</span></span></div>
          ))}
        </Panel>
      </div>
      <div className="two">
        <Panel title="Zapier REST hooks">
          <p className="hx-ink-2">Zapier subscribes itself: POST {'{target_url, event}'} to this URL, then fields come from the sample.</p>
          <span className="hx-row"><Code>{`${ORIGIN}/api/suche/hooks/subscribe`}</Code><CopyButton text={`${ORIGIN}/api/suche/hooks/subscribe`} /></span>
          <span className="hx-label">Sample payload for {form.event}</span>
          <Code>{sample || '…'}</Code><div><CopyButton text={sample} label="Copy sample" /></div>
        </Panel>
        <Panel title="Incoming webhooks" meta={<span className="hx-count">{inbound.length}</span>}>
          {inbound.length === 0 && <p className="hx-ink-2">No incoming mappings yet. "Set up demo automations" adds Typeform applications and Unity staff.</p>}
          {inbound.map((h) => {
            const url = `${ORIGIN}/api/suche/hooks/in/${h.name}`
            return (
              <div key={h.id} className="hx-stack">
                <span className="hx-row"><span className="strong">{h.name}</span><span className="hx-cell-sub">→ {h.target}</span><span className="hx-spacer" />
                  <CopyButton text={url} label="Copy URL" />
                  <button className="hx-btn hx-btn--ghost hx-btn--sm" disabled={action.busy !== null}
                    onClick={() => action.run(`in-${h.id}`, async () => { const r = await postJson(`/api/suche/hooks/in/${h.name}`, INBOUND_SAMPLES[h.name] ?? {}); setResult(`Sample to ${h.name}: ${JSON.stringify(r).slice(0, 140)}`) })}>
                    {action.busy === `in-${h.id}` ? <span className="hx-spinner" /> : null}Send sample</button></span>
                <Code>{url}</Code>
              </div>
            )
          })}
        </Panel>
      </div>
      <Panel title="Workflows">
        {workflows.length === 0 && <p className="hx-ink-2">No workflows yet. "Set up demo automations" adds three.</p>}
        {workflows.map((w) => (
          <div key={w.id} className="hx-row">
            <span className="hx-cell-lines"><span className="strong">{w.name}</span>
              <span className="hx-cell-sub">when {w.when_event}{Object.keys(w.filter).length ? ` (${Object.entries(w.filter).map(([k, v]) => `${k}=${v}`).join(', ')})` : ''} → then {w.actions.map((a) => String(a.type ?? '?')).join(', ')}, {w.runs} runs, last {clock(w.last_run)}</span></span>
            <span className="hx-spacer" />
            <button className="hx-btn hx-btn--sm" aria-pressed={w.active} disabled={action.busy !== null}
              onClick={() => action.run(`wf-${w.id}`, () => update('workflows', w.id, { active: !w.active }))}>{w.active ? 'On' : 'Off'}</button>
          </div>
        ))}
      </Panel>
    </div>
  )
}

function McpAndApi() {
  const [tools, setTools] = useState<{ name: string; description?: string }[] | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => { mcpTools().then((t) => setTools(t as { name: string; description?: string }[])).catch((e: Error) => setErr(e.message)) }, [])
  const url = `${API_HOST}/mcp/suche/`
  const grok = JSON.stringify({ type: 'mcp', server_label: 'findr', server_url: url })  // tools entry for the xAI API
  const json = JSON.stringify({ mcpServers: { findr: { url } } })  // mcp.json for Cursor and any MCP client
  return (
    <Panel title="MCP and API">
      <p className="hx-ink-2">Let other agents drive Findr.</p>
      <span className="hx-row"><Code>{url}</Code><CopyButton text={url} /></span>
      <span className="hx-row"><Code>{grok}</Code><CopyButton text={grok} label="Copy for Grok (xAI API)" /></span>
      <span className="hx-row"><Code>{json}</Code><CopyButton text={json} label="Copy mcp.json" /></span>
      {err && <Badge tone="critical">MCP not reachable: {err}</Badge>}
      {tools && <details><summary className="hx-link">{tools.length} tools</summary><ul className="hx-stack">{tools.map((t) => <li key={t.name} title={t.description}><span className="strong">{t.name}</span></li>)}</ul></details>}
      <a className="hx-link" href="#developers">API keys and REST reference in Developers</a>
    </Panel>
  )
}

type Id = 'database' | 'staff' | 'sheet' | 'email' | 'slack' | 'notion' | 'action' | 'mcp' | 'agents'
type Source = { id: Id; name: string; line: string; icon: ReactNode; demo?: { label: string; url: string } }

const PRACTICE = { label: 'Use the practice mailbox and channel', url: '/api/demo/sandbox/connect' }
const SOURCES: Source[] = [
  { id: 'database', name: 'Your orders', line: 'Shows how much work there is. Findr never changes it.', icon: <Database size={20} /> },
  { id: 'staff', name: 'Your staff list', line: 'So agents know who already works or worked for you.', icon: <Users size={20} /> },
  { id: 'sheet', name: 'Planning sheet', line: 'Shifts needed and filled each week.', icon: <Table2 size={20} /> },
  { id: 'email', name: 'Mail', line: 'Reads new applications. Replies only after you approve.', icon: <Mail size={20} />, demo: { label: 'Try with 6 example mails', url: '/api/suche/email/demo' } },
  { id: 'slack', name: 'Slack', line: 'Posts in a channel when someone is hired or leaves.', icon: <img src={slackLogo} alt="" />, demo: PRACTICE },
  { id: 'notion', name: 'Notion', line: 'Reads your recruiting notes.', icon: <img src={notionLogo} alt="" /> },
  { id: 'action', name: 'HR system', line: 'Gets an update when someone is hired or leaves.', icon: <IdCard size={20} /> },
  { id: 'agents', name: 'Other agents', line: 'Let your own AI agents ask you for a decision.', icon: <Terminal size={20} /> },
  { id: 'mcp', name: 'Other tools', line: "Lets Findr's agents use tools from another system.", icon: <Wrench size={20} /> },
]
const OWN_FIELDS: Partial<Record<Id, Field[]>> = {
  staff: [{ key: 'url', label: 'Link to the list (CSV)', example: 'https://example.com/staff.csv' }],
  action: [{ key: 'url', label: 'Web address that receives updates', example: 'https://hr.example.com/hooks/findr' }],
}
const optional = (f: Field) => f.label.endsWith('(optional)')
const when = (ts: number) => {
  const d = new Date(ts * 1000)
  const day = d.toDateString() === new Date().toDateString() ? 'today' : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  return `${day}, ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}`
}
const plural = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

/** What one source has brought in so far; null while nothing is connected. */
type Brought = { what: string; at: number | null; broken?: boolean } | null

const Bars = ({ of, label }: { of: { name: string; n: number }[]; label: string }) => {
  const max = Math.max(...of.map((b) => b.n))
  return (
    <figure className="ig-reasons"><figcaption className="hx-label">{label}</figcaption>
      {of.map((b) => <div key={b.name}><span>{b.name}</span><i style={{ width: `${(b.n / max) * 100}%` }} /><b>{b.n}</b></div>)}
    </figure>
  )
}

const day = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })

function Weeks({ id, at }: { id: string; at: number | null }) {
  const [weeks, setWeeks] = useState<{ since: string; orders: number }[]>([])
  useEffect(() => { fetch(`/api/suche/connect/${id}/weeks`).then((r) => (r.ok ? r.json() : [])).then(setWeeks).catch(() => setWeeks([])) }, [id, at])
  if (weeks.length < 2) return null
  const max = Math.max(...weeks.map((w) => w.orders)), last = weeks[weeks.length - 1]
  return (
    <figure className="ig-weeks">
      <figcaption className="hx-label">Orders per week</figcaption>
      <div>{weeks.map((w) => <i key={w.since} title={`Week of ${day(w.since)}: ${w.orders.toLocaleString('en-US')} orders`} style={{ height: `${(w.orders / max) * 100}%` }} />)}</div>
      <p><span>{plural(weeks[0].orders, 'order')} in the week of {day(weeks[0].since)}</span><span>{last.orders.toLocaleString('en-US')} in the week of {day(last.since)}</span></p>
    </figure>
  )
}

function StaffLeft({ staff }: { staff: Staff[] }) {
  const why = new Map<string, number>()
  for (const s of staff) if (s.status === 'left' && s.left_reason) why.set(s.left_reason, (why.get(s.left_reason) ?? 0) + 1)
  const top = [...why].map(([name, n]) => ({ name: name[0].toUpperCase() + name.slice(1), n })).sort((a, b) => b.n - a.n).slice(0, 5)
  return top.length ? <Bars label="Why people left" of={top} /> : null
}

const Inbox = ({ emails }: { emails: Email[] }) => (
  <ul className="ig-mails">
    {emails.slice(-5).reverse().map((e) => <li key={e.id}><span>{e.subject || '(no subject)'}</span><span className="hx-ink-2">{e.category || 'new'}</span></li>)}
  </ul>
)

function Form({ source: s, fields, primary }: { source: Source; fields: Field[]; primary: boolean }) {
  const [values, setValues] = useState<Record<string, string>>({})
  const [result, setResult] = useState<{ text: string; why?: string; bad?: boolean } | null>(null)
  const action = useAction()
  const connect = () => action.run('connect', async () => {
    setResult(null)
    if (s.id === 'staff') {
      const r = (await postJson('/api/suche/staff/import-url', { url: values.url ?? '' }, 60000)) as { added: number }
      setResult({ text: `${plural(r.added, 'person', 'people')} added` })
      return
    }
    if (s.id === 'action') {
      const h = (await postJson('/api/suche/hooks', { url: values.url ?? '', preset: 'generic', name: 'Company system', events: ['candidate.hired', 'employee.left'], payload_template: '' })) as { id: string }
      const t = (await postJson(`/api/suche/hooks/${h.id}/test`, {}, 30000)) as { status?: string; error?: string }
      setResult(t.status === 'ok' ? { text: 'Connected, the test message arrived' } : { text: `The test message did not arrive. ${t.error ?? ''}`, bad: true })
      return
    }
    const secret = fields.find((f) => f.secret)
    const config = Object.fromEntries(fields.filter((f) => !f.secret && values[f.key]).map((f) => [f.key, values[f.key]]))
    const c = (await postJson('/api/suche/connect', { kind: s.id, name: s.name, config, secret: secret ? values[secret.key] ?? '' : '', region: '' }, 60000)) as Connection
    setResult(c.status === 'ok' ? { text: 'Connected' } : { text: 'Could not connect. Check the details and try again.', why: c.note, bad: true })
    if (c.status === 'ok') setValues({})
  })
  const input = (f: Field) => (
    <label key={f.key} className="hx-field"><span className="hx-label">{f.label.replace(' (optional)', '')}</span>
      <input className="hx-input" type={f.secret ? 'password' : 'text'} autoComplete="off" required={!optional(f)} value={values[f.key] ?? ''}
        placeholder={f.example?.split('  or  ').pop() ?? ''} onChange={(e) => setValues({ ...values, [f.key]: e.target.value })} /></label>
  )
  const more = fields.filter(optional)
  return (
    <form className="ig-form" onSubmit={(e) => { e.preventDefault(); connect() }}>
      {fields.filter((f) => !optional(f)).map(input)}
      {more.length > 0 && <details><summary>More options</summary><div className="ig-form">{more.map(input)}</div></details>}
      <div className="ig-do">
        <button className={primary ? 'hx-btn hx-btn--primary' : 'hx-btn'} disabled={action.busy !== null}>{action.busy === 'connect' ? <span className="hx-spinner" /> : <Plug size={16} />}Connect</button>
        {s.demo && <button type="button" className="hx-btn hx-btn--ghost" disabled={action.busy !== null}
          onClick={() => action.run('demo', () => postJson(s.demo!.url, {}, 90000))}>{action.busy === 'demo' && <span className="hx-spinner" />}{s.demo.label}</button>}
      </div>
      <ActionError error={action.error} />
      {result && <p className={result.bad ? 'ig-bad' : 'hx-ink-2'} role="status" title={result.why}>{result.text}</p>}
    </form>
  )
}

const READ = new Set(['database', 'mcp', 'notion', 'sheet', 'email'])

/** The row on the left already says what the newest one brought; its line here is for a failure or an older one. */
function Connected({ c, alone }: { c: Connection; alone: boolean }) {
  const action = useAction()
  return (
    <div className="ig-one">
      <span><b>{c.name}</b>{(!alone || c.status !== 'ok') && <span className={c.status === 'error' ? 'ig-bad' : 'hx-ink-2'}>{c.status === 'testing' ? 'Connecting' : c.status === 'error' ? 'Could not be read just now.' : c.note}</span>}</span>
      {READ.has(c.kind) && <button className="hx-btn hx-btn--sm" disabled={action.busy !== null} title="Read it once more now" onClick={() => action.run('sync', () => postJson(`/api/suche/connect/${c.id}/sync`, {}, 90000))}>
        {action.busy ? <span className="hx-spinner" /> : <RefreshCw size={14} />}Read again</button>}
      <ActionError error={action.error} />
    </div>
  )
}

export default function SucheIntegrations() {
  const connections = useItems('connections').filter((c) => c.status === 'ok' || c.last_sync)  // an attempt that has not worked yet keeps its form
  const hooks = useItems('hooks')
  const deliveries = useItems('hook_deliveries')
  const emails = useItems('emails')
  const staff = useItems('staff')
  const outside = useOutsideAgents()
  const [fields, setFields] = useState<Record<string, Field[]>>({})
  const [error, setError] = useState('')
  const [picked, setPicked] = useState<Id | null>(null)
  useEffect(() => {
    fetch('/api/suche/connect/kinds').then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((k: Record<string, { fields?: Field[] }>) => setFields(Object.fromEntries(Object.entries(k).map(([id, v]) => [id, v.fields ?? []]))))
      .catch((e: Error) => setError(`The forms did not load: ${e.message}`))
  }, [])

  const hooksOf = (id: Id): Hook[] => hooks.filter((h) => (id === 'slack' ? h.preset === 'slack' : id === 'action' && h.name === 'Company system'))
  const brought = (id: Id): Brought => {
    if (id === 'staff') return staff.length ? { what: `${plural(staff.length, 'person', 'people')}, ${staff.filter((s) => s.status === 'active').length} still work here`, at: staff[staff.length - 1].at } : null
    if (id === 'agents') return outside.length ? { what: `${plural(outside.length, 'agent')} asked you for a decision`, at: outside[0].at } : null
    const mine = connections.filter((c) => c.kind === id), last = mine[mine.length - 1]
    if (id === 'email' && emails.length) return { what: `${plural(emails.length, 'mail')} read, ${plural(emails.filter((e) => e.category === 'application').length, 'application')}`, at: emails[emails.length - 1].at }
    if (id === 'slack' || id === 'action') {
      const ids = new Set(hooksOf(id).map((h) => h.id)), sent = deliveries.filter((d) => ids.has(d.hook_id) && d.status === 'ok')
      if (last?.status !== 'error' && ids.size) return { what: sent.length ? `${plural(sent.length, 'message')} sent` : 'Ready, nothing sent yet', at: sent.length ? sent[sent.length - 1].at : null }
    }
    return last ? { what: last.status === 'error' ? 'Could not be read' : last.status === 'testing' ? 'Connecting' : last.note, at: last.last_sync, broken: last.status === 'error' } : null
  }
  const rows = SOURCES.map((s) => ({ ...s, got: brought(s.id) }))
  const on = rows.filter((r) => r.got), off = rows.filter((r) => !r.got)
  const open = rows.find((r) => r.id === (picked ?? on[0]?.id ?? 'database'))!
  const openFields = OWN_FIELDS[open.id] ?? fields[open.id] ?? []
  const mine = connections.filter((c) => c.kind === open.id)

  const row = ({ id, name, line, icon, got }: (typeof rows)[number]) => (
    <li key={id}>
      <button className="ig-row" aria-pressed={open.id === id} onClick={() => setPicked(id)}>
        <span className="ig-logo">{icon}</span>
        <span className="ig-text"><b>{name}</b><span className={got?.broken ? 'ig-bad' : undefined}>{got ? got.what : line}</span></span>
        {got ? <span className="ig-when">{got.at ? when(got.at) : ''}</span> : <span className="ig-connect">Connect</span>}
        <ChevronRight size={16} />
      </button>
    </li>
  )
  return (
    <Page title="Integrations">
      <ActionError error={error} />
      <div className="ig">
        <div className="ig-lists">
          {on.length > 0 && <section><h2>Connected</h2><ul>{on.map(row)}</ul></section>}
          <section><h2>Available to connect</h2><ul>{off.map(row)}</ul></section>
        </div>
        <section className="ig-open" aria-label={open.name} key={open.id}>
          <header><span className="ig-logo">{open.icon}</span><div><h2>{open.name}</h2><p className="hx-ink-2">{open.line}</p></div></header>
          {open.id === 'database' && mine.length > 0 && <Weeks id={mine[mine.length - 1].id} at={mine[mine.length - 1].last_sync} />}
          {open.id === 'staff' && <StaffLeft staff={staff} />}
          {open.id === 'email' && emails.length > 0 && <Inbox emails={emails} />}
          {mine.map((c) => <Connected key={c.id} c={c} alone={mine.length === 1} />)}
          {open.id === 'slack' && hooks.some((h) => h.url.includes('/demo/slack/')) && <a className="hx-link" href="/demo/slack" target="_blank" rel="noreferrer"><ExternalLink size={14} />Open the practice channel</a>}
          {open.id === 'email' && mine.some((c) => c.config.smtp_host === 'localhost') && <a className="hx-link" href="/demo/mail?to=jason@applicant.example" target="_blank" rel="noreferrer"><ExternalLink size={14} />Open the practice mailbox</a>}
          {open.id === 'agents' ? <ConnectedAgents />
            : open.got ? <details className="ig-again"><summary>Connect another one</summary><Form source={open} fields={openFields} primary={false} /></details>
              : <Form source={open} fields={openFields} primary />}
        </section>
      </div>
      <details className="ig-fold"><summary><Briefcase size={16} /><b>Job boards</b><span>Choose which boards agents prefer or avoid</span></summary><SourceRules /></details>
      <details className="ig-fold"><summary><Terminal size={16} /><b>Webhooks, workflows and logs</b><span>For developers</span></summary><Automations /><McpAndApi /></details>
    </Page>
  )
}
