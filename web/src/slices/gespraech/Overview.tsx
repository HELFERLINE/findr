import { Bike, ChartColumn, Check, ChevronRight, Clock, IdCard, Inbox, ListChecks, MessageCircleQuestion, PackageCheck, QrCode, Sparkles, UserPlus, UserRound, Video, X, type LucideIcon } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { day, initials, update, useItems, type Candidate, type Decision, type Interview, type Questionnaire } from '../../api'
import { Page } from '../../ui'
import InviteShare from './InviteShare'
import './overview.css'

type Position = { need_id: string; region: string; role: string; start: string; needed: number; hired: number; open: number }
type Row = { interview: Interview; person?: Candidate; decision?: Decision; result: 'hired' | 'rejected' | null }
type Answer = Interview['answers'][number]

const STEPS = [['found', 'Found'], ['invited', 'Invited'], ['interviewed', 'Interviewed'], ['hired', 'Hired']] as const

/** What a question is about, in the order it matters for the job. A question of another kind keeps its own words. */
const TOPICS: [RegExp, string, LucideIcon][] = [
  [/worked|experience/i, 'Experience', PackageCheck],
  [/days|hours|shifts/i, 'Hours', Clock],
  [/own (bike|e-bike|car|scooter)|smartphone/i, 'Equipment', Bike],
  [/licen[cs]e/i, 'Licence', IdCard],
  [/customer|what do you do/i, 'On the job', MessageCircleQuestion],
  [/introduce/i, 'About', UserRound],
]
const topicOf = (a: Answer) => TOPICS.findIndex(([words]) => words.test(a.question))
/** What speaks against somebody comes first. */
const deciding = (answers: Answer[]) => {
  const rank = (a: Answer) => (a.ok === false ? 0 : 10) + (topicOf(a) < 0 ? 4 : topicOf(a))
  return answers.toSorted((a, b) => rank(a) - rank(b)).slice(0, 3)
}

const interviewer = (i: Interview) => i.interviewer_name || 'Tom'
const plain = (role: string) => role.replace('-', ' ').toLowerCase()
const shortDay = (iso: string) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
const secondsOf = (i: Interview, now = Date.now()) => {
  if (!i.started_at) return null
  const start = Date.parse(i.started_at)
  const end = i.ended_at ? Date.parse(i.ended_at) : i.status === 'running' ? now : NaN
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return null
  return Math.round((end - start) / 1000)
}
const mmss = (s: number) => `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`
const durationOf = (i: Interview, now = Date.now()) => {
  const s = secondsOf(i, now)
  return s === null ? '' : mmss(s)
}

export default function Overview() {
  const interviews = useItems('interviews'), people = useItems('candidates'), decisions = useItems('decisions')
  const questionnaires = useItems('questionnaires'), followups = useItems('followups')
  const [positions, setPositions] = useState<Position[] | null>(null)
  const [picked, setPicked] = useState<string>()
  const [door, setDoor] = useState<'questions' | 'scores'>()
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    if (!interviews.some((i) => i.status === 'running' && i.started_at && !i.ended_at)) return
    const tick = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(tick)
  }, [interviews])
  useEffect(() => {
    let stale = false
    fetch('/api/auswertung/bedarf').then((r) => r.json()).then((x) => stale || setPositions(x)).catch(() => stale || setPositions((old) => old ?? []))
    return () => { stale = true }
  }, [interviews, people, decisions])

  const rows: Row[] = interviews.toReversed().map((interview) => {
    const person = people.find((p) => p.id === interview.candidate_id)
    const decision = decisions.find((d) => d.kind === 'hire' && d.candidate_id === interview.candidate_id)
    const result = person?.stage === 'hired' || decision?.chosen === 0 ? 'hired' : person?.stage === 'rejected' || (decision && decision.chosen !== null) ? 'rejected' : null
    return { interview, person, decision, result }
  })
  if (!positions) return <Page className="iv" title="Interviews"><div className="hx-skeleton iv-wait" /></Page>

  const known = new Set(positions.map((p) => p.need_id))
  const keyOf = (r: Row) => (r.person?.need_id && known.has(r.person.need_id) ? r.person.need_id : '')
  const finished = (i: Interview) => i.status === 'done' || i.score != null
  const toDecide = (r: Row) => finished(r.interview) && !r.result
  const sorted = positions.filter((p) => p.needed > 0).sort((a, b) => a.start.localeCompare(b.start))
  const first = rows.find(toDecide) ?? rows.find((r) => !r.result)
  const at = picked ?? (first ? keyOf(first) : sorted[0]?.need_id ?? '')
  const position = sorted.find((p) => p.need_id === at)
  const mine = rows.filter((r) => keyOf(r) === at)
  const others = rows.some((r) => !keyOf(r))
  const slot = (r: Row) => followups.filter((f) => f.rule === 'appointment' && f.slot_at && f.status !== 'cancelled' && (f.target_id === r.interview.id || f.target_id === r.person?.id)).at(-1)?.slot_at ?? null
  const waiting = mine.filter(toDecide)
  const next = mine.filter((r) => !finished(r.interview) && !r.result)
    .sort((a, b) => Number(b.interview.status === 'running') - Number(a.interview.status === 'running') || (slot(a) ?? Infinity) - (slot(b) ?? Infinity))
  const past = mine.filter((r) => r.result && finished(r.interview))
  const timed = interviews.flatMap((i) => i.status === 'done' && i.started_at && i.ended_at ? secondsOf(i) ?? [] : [])
  const average = timed.length ? mmss(Math.round(timed.reduce((a, b) => a + b, 0) / timed.length)) : ''

  return (
    <Page className="iv" title="Interviews"
      actions={<>
        {interviews.some((i) => i.score !== null) && <button className="hx-btn hx-btn--ghost" data-key="c" title="How people score, and how often you decide like the interviewer" onClick={() => setDoor('scores')}><ChartColumn size={16} />Scores</button>}
        {questionnaires.length > 0 && <button className="hx-btn" data-key="q" title="See and change what the interviewer asks" onClick={() => setDoor('questions')}><ListChecks size={16} />Questions</button>}
      </>}>
      {average && <dl className="hx-kv"><div><dt>Average duration</dt><dd>{average}</dd></div></dl>}
      <div className="iv-cols">
        {(sorted.length > 0 || others) && (
          <nav className="iv-nav" aria-label="Positions">
            {sorted.map((p) => (
              <button key={p.need_id} data-row aria-pressed={p.need_id === at} onClick={() => setPicked(p.need_id)} title={`${p.hired} of ${p.needed} hired. Start ${day(p.start)}.`}>
                <span className="iv-nav__name">{p.region}</span>
                {rows.some((r) => keyOf(r) === p.need_id && toDecide(r)) && <i className="iv-dot" role="img" aria-label="Someone waits for your decision" />}
                <span className="iv-nav__open">{p.open > 0 ? `${p.open} to hire` : <Check size={16} aria-label="Everyone hired" />}</span>
              </button>
            ))}
            {others && <button data-row aria-pressed={at === ''} onClick={() => setPicked('')}><span className="iv-nav__name">Other people</span></button>}
          </nav>
        )}
        <div className="iv-main" key={at}>
          {position && <Need position={position} people={people.filter((p) => p.need_id === at && p.stage !== 'rejected')} />}
          {waiting.map((r, i) => <Result key={r.interview.id} row={r} lead={i === 0} now={now} />)}
          {next.length > 0 && (
            <section className="iv-next">
              <h2>{next.length > 1 ? 'Next interviews' : 'Next interview'}</h2>
              {next.map((r, i) => <Next key={r.interview.id} row={r} slot={slot(r)} lead={!waiting.length && i === 0} now={now} />)}
            </section>
          )}
          {mine.length === 0 && <p className="iv-none"><span>No one invited here yet.</span><a className="hx-btn hx-btn--primary" data-key="i" href="#suche"><UserPlus size={16} />See who was found</a></p>}
          {past.length > 0 && (
            <section className="iv-next">
              <h2>Decided</h2>
              {past.map((r) => (
                <details key={r.interview.id} className="iv-past">
                  <summary><ChevronRight size={16} /><b>{r.person?.name ?? 'Unknown'}</b>{r.interview.score !== null && <span>{r.interview.score} of 10</span>}{durationOf(r.interview, now) && <span>{durationOf(r.interview, now)}</span>}<span className="hx-badge" data-tone={r.result === 'hired' ? 'ok' : 'critical'}>{r.result === 'hired' ? 'Hired' : 'Rejected'}</span></summary>
                  <Answers of={r.interview.answers} />
                </details>
              ))}
            </section>
          )}
        </div>
      </div>
      {door === 'scores' && <Door title="Scores" close={() => setDoor(undefined)}><Scores rows={rows} /></Door>}
      {door === 'questions' && <Door title="Questions" close={() => setDoor(undefined)}>{questionnaires.map((q) => <QuestionEditor key={q.id} questionnaire={q} />)}</Door>}
    </Page>
  )
}

/** One seat per person needed, and who is on the way to one. */
function Need({ position: p, people }: { position: Position; people: Candidate[] }) {
  const steps = STEPS.map(([key, label]) => ({ key, label, here: people.filter((c) => c.stage === key) })).filter((s) => s.here.length)
  return (
    <section className="iv-need">
      <div>
        <h2>{p.open > 0 ? <><b>{p.open}</b> {p.hired > 0 ? `more ${plain(p.role)}${p.open === 1 ? '' : 's'}` : `${plain(p.role)}${p.open === 1 ? '' : 's'}`} to hire</> : 'Everyone is hired'}</h2>
        <p>{p.region}, start {day(p.start)}</p>
        <span className="iv-seats" role="img" aria-label={`${p.hired} of ${p.needed} hired`} title={`${p.hired} of ${p.needed} hired`}>
          {Array.from({ length: p.needed }, (_, i) => <UserRound key={i} size={20} data-on={i < p.hired || undefined} />)}
        </span>
      </div>
      {steps.length > 0 && (
        <dl className="iv-way">
          {steps.map((s) => (
            <div key={s.key} data-step={s.key}>
              <dt>{s.label}</dt>
              <dd>{s.here.slice(0, 6).map((c) => <span key={c.id} className="hx-avatar" title={`${c.name}, ${c.role}`}>{initials(c.name)}</span>)}{s.here.length > 6 && <span title={s.here.slice(6).map((c) => c.name).join(', ')}>+{s.here.length - 6}</span>}</dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  )
}

function Result({ row: { interview: i, person, decision }, lead, now }: { row: Row; lead: boolean; now: number }) {
  const duration = durationOf(i, now)
  return (
    <section className="hx-panel iv-result">
      <header>
        {i.score !== null && <Score of={i.score} />}
        <div>
          <h2>{person?.name ?? 'Unknown'}</h2>
          {person && <p title={person.source && `Found on ${person.source}`}>{person.role}</p>}
          {duration && <p>{duration}</p>}
          {decision && <p className="iv-advice" title={i.summary}><Sparkles size={16} />{interviewer(i)} {decision.recommended === 0 ? 'would hire' : 'would not hire'}</p>}
        </div>
        {decision && <a className={lead ? 'hx-btn hx-btn--primary hx-btn--lg' : 'hx-btn'} data-key={lead ? 'h' : undefined} href={`#organization/decisions/${decision.id}`} title="Opens the decision"><Inbox size={16} />Hire or reject</a>}
      </header>
      {i.answers.length > 0
        ? <>
          <ul className="iv-points">
            {deciding(i.answers).map((a) => {
              const [, label, Icon] = TOPICS[topicOf(a)] ?? [null, a.question, MessageCircleQuestion]
              return <li key={a.question} data-no={a.ok === false || undefined}><Icon size={20} /><b>{label}{a.ok === false && <X size={16} aria-label="Speaks against" />}</b><span>{a.evidence}</span></li>
            })}
          </ul>
          <details className="iv-all">
            <summary data-key={lead ? 'a' : undefined}><ChevronRight size={16} />All answers</summary>
            <Answers of={i.answers} />
          </details>
        </>
        : i.summary && <p className="hx-ink-2">{i.summary}</p>}
    </section>
  )
}

/** All interviews together: where the scores lie, and whether people decide as the interviewer advised. */
function Scores({ rows }: { rows: Row[] }) {
  const scores = rows.flatMap((r) => r.interview.score ?? [])
  const bands = ([['0 to 4', 0, 4], ['5 to 6', 5, 6], ['7 to 10', 7, 10]] as const).map(([label, from, to]) => ({ label, n: scores.filter((x) => x >= from && x <= to).length }))
  const decided = rows.filter((r) => r.result && r.decision)
  const same = decided.filter((r) => (r.decision!.recommended === 0) === (r.result === 'hired')).length
  return (
    <>
      <dl className="iv-bands">{bands.filter((b) => b.n).map((b) => <div key={b.label}><dt>{b.label}</dt><dd><i style={{ width: `${(100 * b.n) / scores.length}%` }} />{b.n} {b.n === 1 ? 'person' : 'people'}</dd></div>)}</dl>
      {decided.length > 0 && <p>You decided as the interviewer advised in <b>{same} of {decided.length}</b> cases.</p>}
    </>
  )
}

function Score({ of: n }: { of: number }) {
  const around = 2 * Math.PI * 34
  return (
    <span className="iv-score" role="img" aria-label={`Score ${n} of 10`} title={`${n} of 10 in the interview`}>
      <svg viewBox="0 0 76 76"><circle cx="38" cy="38" r="34" /><circle cx="38" cy="38" r="34" strokeDasharray={`${(around * n) / 10} ${around}`} transform="rotate(-90 38 38)" /></svg>
      <b>{n}</b><small>of 10</small>
    </span>
  )
}

const Answers = ({ of }: { of: Answer[] }) => (
  <ol className="iv-answers">
    {of.map((a, n) => <li key={n}><b>{a.question}</b><span>{a.ok === false && <X size={16} aria-label="Speaks against" />}{a.evidence}</span></li>)}
  </ol>
)

function Next({ row: { interview: i, person }, slot, lead, now }: { row: Row; slot: number | null; lead: boolean; now: number }) {
  const [door, setDoor] = useState(false)
  const name = person?.name ?? 'Unknown'
  const duration = durationOf(i, now)
  const when = i.status === 'running' && i.score == null ? 'On the call now'
    : slot ? new Date(slot * 1000).toLocaleString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
    : `Invited ${shortDay(new Date(i.at * 1000).toISOString())}`
  return (
    <div className="iv-row">
      <span className="hx-avatar hx-avatar--lg">{initials(name)}</span>
      <div><b>{name}</b><span>{when}, with {interviewer(i)}{duration ? `, ${duration}` : ''}</span></div>
      <button className="hx-btn hx-btn--ghost" data-key={lead ? 'l' : undefined} title="Link and QR code to send" onClick={() => setDoor(true)}><QrCode size={16} />Invitation</button>
      <a className={lead ? 'hx-btn hx-btn--primary' : 'hx-btn'} data-key={lead ? 's' : undefined} href={`#/call/${i.id}`} title={`Opens the video call with ${interviewer(i)}`}><Video size={16} />{i.status === 'running' ? 'Open call' : 'Start interview'}</a>
      {door && <Door title={`Invitation for ${name}`} close={() => setDoor(false)}><InviteShare interviewId={i.id} message={person?.message ?? ''} /></Door>}
    </div>
  )
}

function Door({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const box = useRef<HTMLDialogElement>(null)
  useEffect(() => { box.current?.showModal() }, [])
  return (
    <dialog ref={box} className="iv-door" aria-label={title} onClose={close} onClick={(e) => { if (e.target === box.current) box.current?.close() }}>
      <div>
        <header><h2>{title}</h2><button className="hx-btn hx-btn--ghost hx-btn--icon" onClick={() => box.current?.close()} title="Close (Esc)" aria-label="Close"><X size={16} /></button></header>
        {children}
      </div>
    </dialog>
  )
}

function QuestionEditor({ questionnaire: q }: { questionnaire: Questionnaire }) {
  const [intro, setIntro] = useState(q.intro)
  const [questions, setQuestions] = useState(q.questions.join('\n'))
  const [hint, setHint] = useState(q.vision_hint)
  const [note, setNote] = useState('')
  useEffect(() => {
    setIntro(q.intro)
    setQuestions(q.questions.join('\n'))
    setHint(q.vision_hint)
  }, [q.id, q.intro, q.questions, q.vision_hint])
  const save = () => {
    const lines = questions.split('\n').map((line) => line.trim()).filter(Boolean)
    if (lines.length < 5 || lines.length > 6) {
      setNote('Please write five or six questions, one per line.')
      return
    }
    update('questionnaires', q.id, { intro, questions: lines, vision_hint: hint }).then(() => setNote('Saved.'), () => setNote('Could not save.'))
  }
  return (
    <section className="hx-stack">
      <h3>{q.role}</h3>
      <label className="hx-field"><span className="hx-label">Greeting</span><textarea className="hx-textarea" rows={4} value={intro} onChange={(e) => setIntro(e.target.value)} title="{interviewer} becomes the name of the interviewer" /></label>
      <label className="hx-field"><span className="hx-label">Questions, one per line</span><textarea className="hx-textarea" rows={11} value={questions} onChange={(e) => setQuestions(e.target.value)} /></label>
      <label className="hx-field"><span className="hx-label">What to show on camera</span><input className="hx-input" value={hint} onChange={(e) => setHint(e.target.value)} /></label>
      <p className="iv-save"><button className="hx-btn hx-btn--primary" onClick={save}><Check size={16} />Save questions</button><span role="status">{note}</span></p>
    </section>
  )
}
