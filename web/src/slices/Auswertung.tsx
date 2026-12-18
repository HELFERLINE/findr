import { Check, CircleHelp, CornerDownLeft, Pencil, Play, Sparkles, X } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { add, euro, update, useItems } from '../api'
import { FromAgent, Page, Panel } from '../ui'
import { Kanaele } from './AuswertungKanaele'
import { Kurve } from './AuswertungKurve'
import { Leute } from './AuswertungLeute'
import { Included, Rechnung, RuledOut } from './AuswertungRechnung'
import { Dialog, Tip, type Now, type Preview, type Way } from './AuswertungTeile'
import { Summen, Wege, type Row } from './AuswertungWege'
import { useKeys } from '../keys'
import './auswertung.css'

export default function Auswertung() {
  const [now, setNow] = useState<Now | null>(null)
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [open, setOpen] = useState<'' | 'how' | 'why'>('')
  const [changing, setChanging] = useState(false)
  const field = useRef<HTMLInputElement>(null)
  const asking = useRef(0)
  const needs = useItems('needs')
  const decisions = useItems('decisions')
  const activities = useItems('activities')

  // welcher Fall offen ist, steht in der Adresse: #auswertung/<Region>/<Rolle>, oder von einer anderen Seite #auswertung/<need>
  const [, first = '', second = ''] = location.hash.split('/').map(decodeURIComponent)
  const linked = needs.find((n) => n.id === first)
  const [region, role] = linked ? [linked.region, linked.role] : [first, second]
  const of = `?region=${encodeURIComponent(region)}&role=${encodeURIComponent(role)}`
  const show = (r: string, o: string) => { location.hash = `auswertung/${encodeURIComponent(r)}/${encodeURIComponent(o)}` }

  useEffect(() => {
    let stale = false
    fetch(`/api/auswertung/lage${of}`).then((r) => r.json()).then((n) => stale || setNow(n)).catch(() => stale || setError('The server did not answer.'))
    return () => { stale = true }
  }, [needs, decisions, activities.length, of])

  const drop = () => { field.current?.blur(); asking.current++; setPreview(null); setText(''); setError(''); setBusy('') }
  const ask = async (sentence: string) => {
    const turn = ++asking.current
    setText(sentence); setBusy('ask'); setPreview(null); setError('')
    try {
      const r = await fetch('/api/auswertung/vorschau', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text: sentence, region: now!.region, role: now!.role }) })
      if (!r.ok) throw new Error(String(r.status))
      const p = await r.json()
      if (turn === asking.current) setPreview(p)
    } catch { if (turn === asking.current) setError('The server did not answer. Please try again.') } finally { if (turn === asking.current) setBusy('') }
  }
  const run = async (what: string, job: () => Promise<unknown>) => {
    setBusy(what); setError('')
    try { await job(); setNow(await fetch(`/api/auswertung/lage${of}`).then((r) => r.json())) } catch (e) { setError(`That did not work. ${(e as Error).message}`) } finally { setBusy('') }
  }
  const take = () => { field.current?.blur(); return run('take', async () => { await add('plans', { text, region: preview!.region, role: preview!.role, start: preview!.after.start }); show(preview!.region, preview!.role); setPreview(null); setText(''); setChanging(false) }) }
  const play = () => run('play', async () => {
    const r = await fetch(`/api/auswertung/beispiel-gespraeche${of}`, { method: 'POST' })
    if (!r.ok) throw new Error((await r.json()).detail)
  })
  const question = now?.question
  const choose = (i: number) => run(`way${i}`, async () => { await update('decisions', question!.decision_id, { chosen: i }); setChanging(false) })
  const move = now?.move ?? null
  const answer = (i: number) => run('move', () => update('decisions', move!.decision_id, { chosen: i }))

  const asked = !!question && question.chosen === null && !!now?.options.length
  const choosing = !preview && !busy && (asked || changing)
  const applicable = !!preview && (preview.changes.length > 0 || preview.opens) && !busy
  useKeys({
    ...Object.fromEntries([0, 1, 2].map((i) => [String(i + 1), choosing && i < (changing ? question!.labels.length : now!.options.length) && (() => choose(i))])),
    e: () => field.current?.focus(),
    h: !!now && (() => setOpen('how')),
    w: !!question && (() => setOpen('why')),
    c: !!now?.plan && !preview && !busy && (() => setChanging(!changing)),
    p: !!now?.plan && !preview && !busy && play,
    m: !!move && !preview && !busy && (() => answer(0)),
    x: !!move && !preview && !busy && (() => answer(1)),
    Escape: text || preview ? drop : changing && (() => setChanging(false)),
    'ctrl+Enter': applicable && take,
  })

  if (!now) return <Page title="Forecast">{error ? <p className="hx-error">{error}</p> : <span className="hx-spinner" />}</Page>
  const shown = preview?.after ?? now
  const elsewhere = !!preview && (preview.region !== now.region || preview.role !== now.role)
  const before = preview?.changes.length && !preview.opens ? preview.before : undefined
  const cases = preview?.opens ? [...now.cases, { region: preview.region, role: preview.role, place: shown.place, missing: shown.missing }] : now.cases
  const roles = new Set(cases.map((c) => c.role)).size > 1
  const total = Object.values(preview?.planned ?? now.planned).reduce((a, b) => a + b, 0)
  const hired = total - (shown.plan?.hires.reduce((n, h) => n + h.count, 0) ?? total)

  const option = (way: Way, i: number, label: string): Row => {
    const picked = changing && question!.chosen === i
    const best = label === 'Recommended'
    return {
      key: label, way, picked, was: before && (before.options.find((o) => o.label === label) ?? before.plan ?? undefined),
      name: <b className="aw-label">{best && <Sparkles size={18} />}{label}</b>,
      action: !preview && (asked || changing) && (
        <Tip k={String(i + 1)} text={`Makes ${euro(way.cost_eur)} available for hiring and starts the search. You can change it later.`}>
          <button className={`hx-btn aw-cover ${best && !changing ? 'hx-btn--primary' : ''}`} disabled={!!busy} aria-label={`${picked ? 'Keep' : 'Choose'} ${label}`} onClick={() => choose(i)}>{busy === `way${i}` ? <span className="hx-spinner" /> : <Check size={16} />}{picked ? 'Keep' : 'Choose'}</button>
        </Tip>
      ),
    }
  }
  const plan = shown.plan && !changing
  const rows: Row[] = plan
    ? [{
        key: 'plan', way: shown.plan!, was: before?.plan ?? undefined,
        name: <span className="aw-progress"><b>{hired} of {total} hired</b><span className="meter"><i style={{ width: `${(100 * hired) / total}%` }} /></span></span>,
        action: !preview && <Tip k="c" text="Shows the other ways again. Nothing changes until you choose one."><button className="hx-btn" onClick={() => setChanging(true)}><Pencil size={16} />Change</button></Tip>,
      }]
    : changing && !preview
      ? now.asked.flatMap((w, i) => (w ? [option(w, i, question!.labels[i])] : []))
      : shown.options.map((w, i) => option(w, i, w.label))

  return (
    <div className="aw cast">
      <Page title="Forecast" meta={cases.length < 2 ? <span className="hx-ink-2">{now.role}, {now.place}</span> : (
        <span className="aw-cases" role="group" aria-label="Forecast for">{cases.map((c) => (
          <button key={`${c.region}/${c.role}`} className="hx-chip" aria-pressed={c.region === shown.region && c.role === shown.role} disabled={!!busy} onClick={() => { drop(); setChanging(false); show(c.region, c.role) }}>
            {c.place}{roles && `, ${c.role}`}{c.missing !== null && <span className="hx-count" title={`${c.missing} people missing`}>{c.missing}</span>}
          </button>
        ))}</span>
      )}>
        <form className="ask" onSubmit={(e: FormEvent) => { e.preventDefault(); ask(text) }}>
          <span className="aw-field"><input ref={field} data-key="e" className="hx-input" aria-label="What changed?" placeholder="What changed? New contract, other date, discount …" value={text} onChange={(e) => { asking.current++; setText(e.target.value); setPreview(null); setBusy('') }} required /></span>
          <Tip k="⏎" text="Shows what this sentence would change. Nothing is saved yet."><button className="hx-btn" disabled={!!busy}>{busy === 'ask' ? <span className="hx-spinner" /> : <CornerDownLeft size={16} />}Try it</button></Tip>
        </form>
        <div className="aw-under">
          {error ? <p className="hx-error">{error}</p>
            : preview ? <>
              <div className="aw-read">{elsewhere && <p><b>{preview.opens ? `This opens a forecast for ${shown.place}.` : `This is about ${shown.place}.`}</b> {now.place} stays as it is.</p>}{[...preview.changes.map((c) => c.why), preview.unclear].filter(Boolean).map((t) => <FromAgent key={t}>{t}</FromAgent>)}</div>
              <Tip k="esc" text="Back to the forecast as it was."><button className="hx-btn hx-btn--ghost" onClick={drop}><X size={16} />Discard</button></Tip>
              {(preview.changes.length > 0 || preview.opens) && <Tip k="ctrl ⏎" text="Keeps this in the forecast. Every agent works with the new numbers."><button className="hx-btn hx-btn--primary" disabled={!!busy} onClick={take}>{busy === 'take' ? <span className="hx-spinner" /> : <Check size={16} />}Apply</button></Tip>}
            </>
            : busy === 'ask' ? <span className="hx-ink-2">Reading the sentence …</span>
            : text ? null
            : <div className="aw-examples">{now.examples.map((x) => <button key={x} className="hx-chip" title={x} onClick={() => ask(x)}><span>{x}</span></button>)}</div>}
        </div>
        <div className="hx-stack">
          {shown.history.length
            ? <Kurve key={`${shown.region}/${shown.role}`} s={shown} before={preview ? before ?? shown : undefined} how={() => setOpen('how')} />
            : <section className="hx-panel"><Leute s={shown} before={before} how={() => setOpen('how')} /></section>}
          {rows.length > 0 && (
            <Panel title={plan ? 'Your plan' : 'Choose a way to find them'} meta={<>
              {changing && !preview && <Tip k="esc" text="Keeps your plan."><button className="hx-btn hx-btn--ghost" onClick={() => setChanging(false)}><X size={16} />Back</button></Tip>}
              {question && !elsewhere && <Tip k="w" text="Why the agent recommends this: every deadline compared."><button className="hx-btn hx-btn--ghost" onClick={() => setOpen('why')}><CircleHelp size={16} />Why</button></Tip>}
            </>}><Wege rows={rows} s={shown} before={before} channels={shown.channels} /></Panel>
          )}
          {!elsewhere && <Panel title="Interviews and cost per hire" meta={
            <Tip k="p" text={now.plan ? 'Plays six interviews, one after the other.' : 'Choose a way first.'}>
              <button className="hx-btn" onClick={play} disabled={!!busy || !now.plan || !!preview}>{busy === 'play' ? <span className="hx-spinner" /> : <Play size={16} />}Play 6 interviews</button>
            </Tip>
          }><Kanaele now={now} after={before && shown} move={move} answer={answer} busy={busy === 'move'} locked={!!busy || !!preview} /></Panel>}
        </div>
      </Page>
      {open === 'how' && <Dialog title="How this is calculated" close={() => setOpen('')}>{shown.new ? <p>{shown.place} has no orders yet, so there is no trend to calculate: the number comes from what you said.</p> : <><Rechnung s={shown} /><RuledOut s={shown} /></>}<Included inputs={now.inputs} /></Dialog>}
      {open === 'why' && question && <Dialog title="Why this way" close={() => setOpen('')}>{shown.ways.length > 0 && <Summen s={shown} />}<FromAgent>{question.reason}</FromAgent></Dialog>}
    </div>
  )
}
