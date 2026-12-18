import { useState } from 'react'
import { Copy } from 'lucide-react'
import { useItems, type Decision } from '../api'
import { Badge, Panel } from '../ui'
import { agentName, DEMO_AGENT } from './EntscheidenMandate'
import './connected-agents.css'

const OURS = new Set([
  'suche', 'auswertung', 'gespraech', 'management', 'scout', 'sourcer', 'pruefer', 'kanal', 'chef',
  'forecast', 'followup', 'mailroom', 'onboarding', 'autopilot',
  DEMO_AGENT.toLowerCase(),
])

const API_HOST = `${location.protocol}//${location.hostname}:8000`

function latestOutside(decisions: Decision[]) {
  const by = new Map<string, Decision>()
  for (const d of decisions) {
    const key = d.asked_by.trim().toLowerCase()
    if (!key || OURS.has(key) || key.endsWith('(demo)')) continue
    const prev = by.get(key)
    if (!prev || d.at >= prev.at) by.set(key, d)
  }
  return [...by.values()].sort((a, b) => b.at - a.at)
}

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false)
  return (
    <button type="button" className="hx-btn hx-btn--ghost hx-btn--sm" onClick={() => navigator.clipboard.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500) })}>
      <Copy size={14} />{done ? 'Copied' : 'Copy'}
    </button>
  )
}

/** The latest question of every agent that is not one of ours, newest first. */
export const useOutsideAgents = () => latestOutside(useItems('decisions'))

export default function ConnectedAgents() {
  const rows = useOutsideAgents()
  const cmd = `grok mcp add --transport http findr ${API_HOST}/mcp/`
  return (
    <div className="ca">
      <Panel title="Bring your own agent">
        {rows.length === 0 && <p className="hx-ink-2">No questions from outside agents yet.</p>}
        {rows.map((d) => (
          <div key={d.asked_by.trim().toLowerCase()} className="hx-row ca-row">
            <span className="strong">{agentName(d.asked_by.trim())}</span>
            <a className="hx-link" href={`#entscheiden/${d.id}`}>{d.question}</a>
            <span className="hx-spacer" />
            {d.chosen === null
              ? <Badge tone="warning">Waiting for you</Badge>
              : <Badge tone="ok">Answered: {d.options[d.chosen]?.label}</Badge>}
          </div>
        ))}
        <p className="hx-ink-2">Run this in your terminal to connect Grok Build, so it can ask you for a decision.</p>
        <span className="hx-row ca-cmd">
          <code>{cmd}</code>
          <CopyButton text={cmd} />
        </span>
      </Panel>
    </div>
  )
}
