import { BookOpen, Copy, KeyRound, Plus, Trash2, Webhook } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge, Page, Panel } from '../ui'
import { ActionError, errorText, postJson } from './useAction'
import './settings.css'

/** Developers: API keys, the public API reference, webhooks and MCP. Short labels, details on demand. */

type Key = { id: string; name: string; hint: string; created: number; last_used: number | null; revoked: number | null; key?: string }
type Op = { method: string; path: string; summary: string; description: string; body: boolean; params: string[] }
type Lang = 'curl' | 'JavaScript' | 'Python'

const BASE = location.origin
const PLACEHOLDER = 'fk_live_YOUR_KEY'
const when = (ts: number | null) => (ts ? new Date(ts * 1000).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')

const SAMPLE_BODY: Record<string, unknown> = {
  '/api/v1/needs': { region: 'Singapore', role: 'Food rider', required: 10, available: 0, start: '2027-01-15', reason: 'Monsoon peak' },
  '/api/v1/decisions/{id}/answer': { chosen: 0 },
  '/api/v1/kaltstart': { text: 'Delivery service in Singapore needs 20 riders from January' },
}

export function CopyBtn({ text, label = 'Copy' }: { text: string; label?: string }) {
  const [done, setDone] = useState(false)
  return (
    <button className="hx-btn hx-btn--ghost hx-btn--sm" title="Copy to clipboard" onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500) })}>
      <Copy size={14} />{done ? 'Copied' : label}
    </button>
  )
}

function snippet(lang: Lang, op: Op, key: string): string {
  const url = `${BASE}${op.path.replace('{id}', 'ID')}`
  const body = op.body ? JSON.stringify(SAMPLE_BODY[op.path] ?? {}) : ''
  if (lang === 'curl') return [`curl ${op.method === 'GET' ? '' : `-X ${op.method} `}${url} \\`, `  -H "Authorization: Bearer ${key}"${body ? ' \\' : ''}`, ...(body ? [`  -H "Content-Type: application/json" \\`, `  -d '${body}'`] : [])].join('\n')
  if (lang === 'JavaScript') return `const res = await fetch("${url}", {\n  method: "${op.method}",\n  headers: { Authorization: "Bearer ${key}"${body ? ', "Content-Type": "application/json"' : ''} },${body ? `\n  body: JSON.stringify(${body}),` : ''}\n})\nconsole.log(await res.json())`
  return `import requests\n\nr = requests.${op.method.toLowerCase()}(\n    "${url}",\n    headers={"Authorization": "Bearer ${key}"},${body ? `\n    json=${body.replace(/true/g, 'True').replace(/false/g, 'False')},` : ''}\n)\nprint(r.json())`
}

function Keys({ onNew }: { onNew: (key: string) => void }) {
  const [keys, setKeys] = useState<Key[]>([])
  const [name, setName] = useState('')
  const [fresh, setFresh] = useState<Key | null>(null)
  const [error, setError] = useState('')
  const load = () => fetch('/api/public_api/keys').then((r) => r.json()).then(setKeys).catch((e) => setError(errorText(e)))
  useEffect(() => { load() }, [])
  const create = async () => {
    setError('')
    try {
      const k = (await postJson('/api/public_api/keys', { name: name || 'API key' })) as Key
      setFresh(k); setName(''); onNew(k.key ?? ''); load()
    } catch (e) { setError(errorText(e)) }
  }
  const revoke = async (id: string) => {
    await fetch(`/api/public_api/keys/${id}`, { method: 'DELETE' })
    if (fresh?.id === id) setFresh(null)
    load()
  }
  const live = keys.filter((k) => !k.revoked)
  return (
    <Panel title={<><KeyRound size={16} /> API keys</>} meta={<Badge tone={live.length ? 'ok' : ''}>{live.length} active</Badge>}>
      <div className="st-row">
        <input className="hx-input" placeholder="Key name, e.g. Zapier" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && create()} />
        <button className="hx-btn hx-btn--primary" onClick={create}><Plus size={16} />Create key</button>
      </div>
      <ActionError error={error} />
      {fresh?.key && (
        <div className="st-secret" role="status">
          <Badge tone="warning">Shown once</Badge>
          <code>{fresh.key}</code>
          <CopyBtn text={fresh.key} />
        </div>
      )}
      {keys.length > 0 && (
        <div className="st-scroll">
          <table className="hx-table">
            <thead><tr><th>Name</th><th>Key</th><th>Created</th><th>Last used</th><th /></tr></thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td>{k.name}</td>
                  <td><code>{k.hint}</code></td>
                  <td>{when(k.created)}</td>
                  <td>{when(k.last_used)}</td>
                  <td className="st-end">{k.revoked ? <Badge tone="">Revoked</Badge> : <button className="hx-btn hx-btn--ghost hx-btn--sm" title="Revoke: apps using this key stop working" onClick={() => revoke(k.id)}><Trash2 size={14} />Revoke</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  )
}

function Reference({ apiKey }: { apiKey: string }) {
  const [ops, setOps] = useState<Op[]>([])
  const [lang, setLang] = useState<Lang>('curl')
  const [error, setError] = useState('')
  useEffect(() => {
    fetch('/openapi.json').then((r) => r.json()).then((spec) => {
      const out: Op[] = []
      for (const [path, item] of Object.entries(spec.paths as Record<string, Record<string, { summary?: string; description?: string; requestBody?: unknown; parameters?: { name: string; in: string }[] }>>)) {
        if (!path.startsWith('/api/v1/')) continue
        for (const [method, o] of Object.entries(item)) out.push({ method: method.toUpperCase(), path, summary: o.summary ?? path, description: o.description ?? '', body: !!o.requestBody, params: (o.parameters ?? []).filter((p) => p.in === 'query').map((p) => p.name) })
      }
      setOps(out)
    }).catch((e) => setError(errorText(e)))
  }, [])
  const key = apiKey || PLACEHOLDER
  return (
    <Panel title="API reference" meta={<div className="st-tabs" role="tablist">{(['curl', 'JavaScript', 'Python'] as Lang[]).map((l) => <button key={l} role="tab" className="hx-chip" aria-pressed={lang === l} onClick={() => setLang(l)}>{l}</button>)}</div>}>
      <div className="st-base"><span className="hx-ink-2">Base URL</span><code>{BASE}/api/v1</code><span className="hx-ink-2">Auth</span><code>Authorization: Bearer &lt;key&gt;</code></div>
      <ActionError error={error} />
      <div className="st-ops">
        {ops.map((o) => (
          <details key={o.method + o.path} className="st-op">
            <summary><span className="st-method" data-m={o.method}>{o.method}</span><code>{o.path.replace('/api/v1', '')}</code><span className="st-op__sum">{o.summary}</span></summary>
            <p className="hx-ink-2">{o.description}{o.params.length > 0 && <> Query: {o.params.map((p) => <code key={p}> {p}</code>)}</>}</p>
            <div className="st-code"><pre>{snippet(lang, o, key)}</pre><CopyBtn text={snippet(lang, o, key)} /></div>
          </details>
        ))}
      </div>
    </Panel>
  )
}

function Hooks() {
  const [events, setEvents] = useState<string[]>([])
  useEffect(() => { fetch('/api/suche/hooks/events').then((r) => r.json()).then(setEvents).catch(() => setEvents([])) }, [])
  return (
    <Panel title={<><Webhook size={16} /> Webhooks</>} meta={<a className="hx-btn hx-btn--sm" href="#integrations">Manage hooks</a>}>
      <div className="st-chips">{events.map((e) => <span key={e} className="hx-chip" title={`Sent when ${e.replace('.', ' ').replace('_', ' ')}`}>{e}</span>)}</div>
    </Panel>
  )
}

function Mcp() {
  const url = `${BASE}/mcp/suche/`
  const grok = JSON.stringify({ type: 'mcp', server_label: 'findr', server_url: url })  // tools entry for the xAI API
  const json = JSON.stringify({ mcpServers: { findr: { url } } })  // mcp.json for Cursor and any MCP client
  return (
    <Panel title="MCP server" meta={<Badge tone="violet">For agents</Badge>}>
      <div className="st-code"><pre>{url}</pre><CopyBtn text={url} label="Copy URL" /></div>
      <div className="st-code"><pre>{grok}</pre><CopyBtn text={grok} label="Copy for Grok (xAI API)" /></div>
      <div className="st-code"><pre>{json}</pre><CopyBtn text={json} label="Copy mcp.json" /></div>
    </Panel>
  )
}

export default function Developers() {
  const [key, setKey] = useState('')
  return (
    <Page title="Developers" actions={<a className="hx-btn" href="/docs" target="_blank" rel="noreferrer"><BookOpen size={16} />Full API docs</a>}>
      <div className="st-grid">
        <div className="hx-stack">
          <Keys onNew={setKey} />
          <Reference apiKey={key} />
        </div>
        <div className="hx-stack">
          <Hooks />
          <Mcp />
        </div>
      </div>
    </Page>
  )
}
