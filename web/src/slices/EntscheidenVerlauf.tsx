import { useEffect, useState, type ReactNode } from 'react'
import { ChevronRight, Sparkles, Undo2, User } from 'lucide-react'
import { euro, stream } from '../api'
import { toast } from '../motion'
import { agentName } from './EntscheidenMandate'
import { Spur } from './EntscheidenSpur'
import { postJson, useAction } from './useAction'

/** Eine Zeile im Verlauf, gerechnet am Server. `agent` ist leer, wenn ein Mensch entschieden hat; `changes` zählt die Schritte in der Spur danach. */
export type Entry = {
  key: string; decision_id: string; at: number; undone_at: number | null; question: string; strong: string; rest: string
  cost_eur: number; agent: string; asked_by: string; example: boolean; final: string; changes: number; group: string; outlet: string
}

export function useHistory(): Entry[] {
  const [rows, setRows] = useState<Entry[]>([])
  useEffect(() => {
    let stale = false, timer = 0
    const load = () => fetch('/api/entscheiden/verlauf').then((r) => r.json()).then((x) => stale || setRows(x)).catch(() => {})
    const soon = () => { clearTimeout(timer); timer = window.setTimeout(load, 400) }
    load()
    stream.addEventListener('changes', soon)
    return () => { stale = true; clearTimeout(timer); stream.removeEventListener('changes', soon) }
  }, [])
  return rows
}

const when = (at: number) => {
  const d = new Date(at * 1000)
  return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }) : d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
}

export const said = (e: Entry) => <><b>{e.strong}</b>{e.rest && `, ${e.rest}`}</>

export function UndoButton({ entry: e, onUndone }: { entry: Entry; onUndone: (id: string) => void }) {
  const act = useAction()
  const undo = async () => {
    const r = await postJson(`/api/entscheiden/rueckgaengig/${e.decision_id}`) as { stays: string }
    toast('Undone. The question is open again.', r.stays)
    onUndone(e.decision_id)
  }
  if (e.final) return <button className="hx-btn hx-btn--sm en-undo" aria-disabled="true" title={e.final}><Undo2 size={15} />Undo</button>
  return (
    <button className="hx-btn hx-btn--sm en-undo" data-key="z" disabled={act.busy !== null} title={act.error || 'Takes the answer back and opens the question again'} onClick={() => act.run('undo', () => undo().catch((x) => { toast('Not undone', x.message, 'critical'); throw x }))}>
      {act.busy ? <span className="hx-spinner" /> : <Undo2 size={15} />}Undo
    </button>
  )
}

/** Anzeigen, die ein Agent allein geschaltet hat, sind eine Zeile; die eines Menschen nur, wenn sie am selben Tag aufeinander folgen. */
function grouped(rows: Entry[]): Entry[][] {
  const out: Entry[][] = []
  for (const e of rows) {
    const fits = (g: Entry[]) => !!e.group && !e.undone_at && !g[0].undone_at && g[0].group === e.group && g[0].agent === e.agent
    const home = e.agent ? out.find(fits) : out.length > 0 && fits(out.at(-1)!) && new Date(out.at(-1)![0].at * 1000).toDateString() === new Date(e.at * 1000).toDateString() ? out.at(-1) : undefined
    if (home) home.push(e)
    else out.push([e])
  }
  return out
}

const Who = ({ agent }: { agent: string }) => (
  <span className="vl-who" data-agent={agent ? true : undefined} role="img" aria-label={agent ? agentName(agent) : 'You'} title={agent ? `${agentName(agent)} decided this alone` : 'You decided this'}>{agent ? <Sparkles size={15} /> : <User size={15} />}</span>
)

const Changes = ({ n }: { n: number }) => n > 0 && <span className="vl-changes" title="Recorded steps that came out of this decision">{n} {n === 1 ? 'change' : 'changes'}</span>

function Line({ time, agent, text, changes, undone, undo, children }: { time?: string; agent?: string; text: ReactNode; changes: number; undone?: string; undo?: ReactNode; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <li className="vl-line" data-undone={undone ? true : undefined} data-open={open || undefined}>
      <div className="vl-row">
        <button className="vl-open" data-row aria-expanded={open} onClick={() => setOpen(!open)}>
          <time>{time}</time>
          {agent !== undefined && <Who agent={agent} />}
          <span className="vl-text">{text}</span>
          {undone ? <span className="vl-changes">Undone {undone}</span> : <Changes n={changes} />}
          <ChevronRight size={16} className="vl-arrow" />
        </button>
        {undo}
      </div>
      {open && children(() => setOpen(false))}
    </li>
  )
}

const One = ({ entry: e, time, onUndone, inside }: { entry: Entry; time?: string; onUndone: (id: string) => void; inside?: boolean }) => (
  <Line time={time} agent={inside ? undefined : e.agent} text={said(e)} changes={e.changes} undone={e.undone_at ? when(e.undone_at) : undefined} undo={!e.undone_at && <UndoButton entry={e} onUndone={onUndone} />}>
    {(close) => <Spur id={e.decision_id} close={close} />}
  </Line>
)

/** Alle Entscheidungen, eigene und die der Agents, neueste zuerst: je Zeile ein fertiger Satz. */
export function Verlauf({ rows, onUndone }: { rows: Entry[]; onUndone: (id: string) => void }) {
  const groups = grouped(rows)
  return (
    <section className="hx-panel vl">
      <h2>What you and the agents decided</h2>
      {rows.length === 0 && <p className="hx-ink-2">Nothing decided yet</p>}
      <ul>{groups.map((g, i) => {
        const now = when(g[0].at), time = i > 0 && when(groups[i - 1][0].at) === now ? undefined : now
        if (g.length === 1) return <One key={g[0].key} entry={g[0]} time={time} onUndone={onUndone} />
        return (
          <Line key={g.at(-1)!.key} time={time} agent={g[0].agent} changes={0}
            text={<><b>{g.length} ads, {euro(g.reduce((sum, e) => sum + e.cost_eur, 0))}</b>, on {new Intl.ListFormat('en-GB').format([...new Set(g.map((e) => e.outlet))])}</>}>
            {() => <ul className="vl-inner">{g.map((e) => <One key={e.key} entry={e} onUndone={onUndone} inside />)}</ul>}
          </Line>
        )
      })}</ul>
    </section>
  )
}
