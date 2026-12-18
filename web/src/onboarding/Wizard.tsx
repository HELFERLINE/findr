import { ArrowLeft, ArrowRight, Check, Copy, Database, FileSpreadsheet, KeyRound, Lock, Mail, MessageSquare, Plug, Rocket, Server, Sparkles, Webhook, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import FindrLogo from '../brand/FindrLogo'
import { still } from '../motion'
import { call, either, W, type CompanyDraft, type Insight, type Question, type Session } from './api'
import './wizard.css'

const STEPS = ['Welcome', 'Company', 'Data', 'Questions', 'Keys', 'Rules', 'Goal', 'Launch']
const EMPTY: CompanyDraft = { name: '', website: '', industry: '', locations: [], roles: [], tone: '', benefits: [], employment_model: '' }
const MODELS: [string, string][] = [['', 'Not sure yet'], ['employees', 'Employees'], ['freelance', 'Freelancers'], ['order_based', 'Paid per order'], ['mixed', 'A mix']]

type Work = { title: string; facts: string[]; busy: boolean; error?: string; retry?: () => void } | null

const list = (s: string) => s.split(',').map((x) => x.trim()).filter(Boolean)

/** The first-run setup: eight short steps, each skippable, with screens where you watch the agent work. Route `#/welcome`. */
export default function Wizard() {
  const [s, setS] = useState<Session | null>(null)
  const [dir, setDir] = useState(1)
  const [work, setWork] = useState<Work>(null)
  const [error, setError] = useState('')
  const [leaving, setLeaving] = useState(false)
  const nextRef = useRef<() => void>(() => {})

  useEffect(() => {
    localStorage.setItem('findr.welcome', '1')
    const fresh = location.hash.includes('fresh')
    call<Session>('GET', `${W}/session${fresh ? '?fresh=true' : ''}`).then((x) => setS(x.done ? { ...x, step: 0 } : x)).catch((e) => setError(e.message))
  }, [])

  const save = useCallback((patch: Partial<Session['data']>, step?: number) => {
    setS((old) => {
      if (!old) return old
      const next = { ...old, data: { ...old.data, ...patch }, step: step ?? old.step }
      call('PATCH', `${W}/session/${old.id}`, { data: patch, step: next.step }).catch(() => {})
      return next
    })
  }, [])

  const go = (step: number) => {
    if (!s) return
    setDir(step >= s.step ? 1 : -1)
    setError('')
    save({}, Math.max(0, Math.min(STEPS.length - 1, step)))
  }

  /** Runs a job behind a working screen: the facts it returns fly in one by one. */
  const watch = async (title: string, job: () => Promise<string[]>) => {
    setWork({ title, facts: [], busy: true })
    const attempt = async () => {
      setWork({ title, facts: [], busy: true })
      try {
        const facts = await job()
        setWork({ title, facts: facts.length ? facts : ['Nothing new found, we will learn as we go'], busy: false })
      } catch (e) {
        setWork({ title, facts: [], busy: false, error: (e as Error).message, retry: attempt })
      }
    }
    await attempt()
  }

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== 'Enter' || e.shiftKey || e.isComposing) return
      const t = e.target as HTMLElement
      if (t.closest('textarea, button, a, [role="button"]')) return
      e.preventDefault()
      nextRef.current()
    }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [])

  if (!s) {
    return (
      <div className="ow">
        <div className="ow__center">{error ? <Problem text={error} retry={() => location.reload()} /> : <span className="hx-spinner" />}</div>
      </div>
    )
  }

  const d = s.data
  const company = d.company ?? EMPTY
  const props = { s, save, go, watch, setError, nextRef, setLeaving }
  const pages: ReactNode[] = [
    <Welcome key="w" {...props} />, <Company key="c" {...props} />, <Connect key="d" {...props} />, <Questions key="q" {...props} />,
    <Keys key="k" {...props} />, <Rules key="r" {...props} />, <GoalStep key="g" {...props} />, <Launch key="l" {...props} />,
  ]

  if (work) {
    nextRef.current = () => !work.busy && !work.error && setWork(null)
  }

  return (
    <div className={`ow${leaving ? ' ow--leaving' : ''}`}>
      <header className="ow__top">
        <FindrLogo />
        <ol className="ow__progress" aria-label="Setup progress">
          {STEPS.map((name, i) => (
            <li key={name} data-state={i < s.step ? 'done' : i === s.step ? 'now' : undefined}>
              <button onClick={() => i <= s.step + 1 && go(i)} disabled={i > s.step + 1} title={name} aria-current={i === s.step ? 'step' : undefined}>
                <span className="ow__bar" /><span className="ow__name">{name}</span>
              </button>
            </li>
          ))}
        </ol>
        <a className="hx-btn hx-btn--ghost" href="#suche" title="Close setup; you can come back with Setup on the left">Skip setup<X size={16} /></a>
      </header>
      <main className="ow__stage">
        {work ? (
          <Working work={work} onDone={() => setWork(null)} />
        ) : (
          <section key={s.step} className="ow__step" data-dir={dir > 0 ? 'fwd' : 'back'}>
            {error && <Problem text={error} />}
            {pages[s.step]}
          </section>
        )}
      </main>
      {!work && s.step > 0 && (
        <footer className="ow__foot">
          <button className="hx-btn hx-btn--ghost" onClick={() => go(s.step - 1)}><ArrowLeft size={16} />Back</button>
          <span className="ow__hint">{company.name ? `Setting up ${company.name}` : 'Press Enter to go on'}</span>
          {s.step < STEPS.length - 1 && <button className="hx-btn hx-btn--ghost" onClick={() => go(s.step + 1)}>Skip this step</button>}
          {s.step < STEPS.length - 1 && <button className="hx-btn hx-btn--primary" onClick={() => nextRef.current()}>Continue<ArrowRight size={16} /></button>}
        </footer>
      )}
      {leaving && <div className="ow__launch" aria-hidden><FindrLogo height={76} /></div>}
    </div>
  )
}

type P = {
  s: Session
  save: (patch: Partial<Session['data']>, step?: number) => void
  go: (step: number) => void
  watch: (title: string, job: () => Promise<string[]>) => Promise<void>
  setError: (e: string) => void
  nextRef: React.MutableRefObject<() => void>
  setLeaving: (b: boolean) => void
}

function Problem({ text, retry }: { text: string; retry?: () => void }) {
  return (
    <div className="ow__problem" role="alert">
      <span className="hx-badge" data-tone="critical">Problem</span>
      <span>{text}</span>
      {retry && <button className="hx-btn hx-btn--ghost" onClick={retry}>Try again</button>}
    </div>
  )
}

/** The screen between steps: a calm pulse while the agent works, then its findings fly in one after another. */
function Working({ work, onDone }: { work: NonNullable<Work>; onDone: () => void }) {
  const [shown, setShown] = useState(0)
  useEffect(() => {
    if (still()) return setShown(work.facts.length)
    setShown(0)
    if (!work.facts.length) return
    const t = setInterval(() => setShown((n) => (n >= work.facts.length ? (clearInterval(t), n) : n + 1)), 380)
    return () => clearInterval(t)
  }, [work.facts])
  const finished = !work.busy && shown >= work.facts.length
  return (
    <section className="ow__work" aria-live="polite">
      <div className="ow__orb" data-busy={work.busy || undefined}><Sparkles size={28} /></div>
      <h1 className="ow__title">{work.title}</h1>
      <p className="ow__lead">{work.busy ? 'Findr is working on it. This takes a few seconds.' : work.error ? 'That did not work.' : 'Here is what Findr found.'}</p>
      {work.error && <Problem text={work.error} retry={work.retry} />}
      {work.busy && <ul className="ow__facts">{[0, 1, 2].map((i) => <li key={i} className="hx-skeleton ow__ghost" />)}</ul>}
      <ul className="ow__facts">
        {work.facts.slice(0, shown).map((f, i) => (
          <li key={i} className="ow__fact"><Check size={16} />{f}</li>
        ))}
      </ul>
      {(finished || work.error) && <button className="hx-btn hx-btn--primary" onClick={onDone} autoFocus>{work.error ? 'Continue anyway' : 'Looks good'}<ArrowRight size={16} /></button>}
    </section>
  )
}

function Head({ step, title, lead }: { step: number; title: string; lead: string }) {
  return (
    <div className="ow__head">
      <span className="ow__kicker">Step {step} of 7</span>
      <h1 className="ow__title">{title}</h1>
      <p className="ow__lead">{lead}</p>
    </div>
  )
}

/* ---------- 0 Welcome ---------- */

function Welcome({ save, go, nextRef }: P) {
  const [busy, setBusy] = useState(false)
  const demo = async () => {
    setBusy(true)
    type Demo = { name: string; legal_name?: string; website_url?: string; db_url?: string }
    const info = await either(() => call<Demo>('GET', '/api/suche/demo-business'), () => call<Demo>('GET', `${W}/demo`))
      .catch(() => call<{ company: string; website: string }>('GET', '/api/demo/examples').then((e): Demo => ({ name: e.company, website_url: e.website })))
      .catch((): Demo => ({ name: '', website_url: '' }))
    save({ demo: true, db_url: info.db_url ?? '', company: { ...EMPTY, name: info.legal_name || info.name, website: info.website_url ? new URL(info.website_url, location.origin).href : '' } }, 1)
    setBusy(false)
  }
  nextRef.current = () => go(1)
  return (
    <div className="ow__welcome">
      <div className="ow__logo"><FindrLogo height={84} /></div>
      <p className="ow__lead ow__lead--big">Findr finds, calls and interviews people for your field team. You only say yes or no.</p>
      <div className="ow__row">
        <button className="hx-btn hx-btn--primary hx-btn--lg" onClick={() => go(1)} autoFocus>Start<ArrowRight size={16} /></button>
        <button className="hx-btn hx-btn--lg" onClick={demo} disabled={busy}>{busy ? <span className="hx-spinner" /> : <Sparkles size={16} />}Use demo business</button>
      </div>
      <p className="ow__small">Takes about two minutes. You can skip anything.</p>
    </div>
  )
}

/* ---------- 1 Company ---------- */

function Company({ s, save, go, watch, setError, nextRef }: P) {
  const ex = useExamples()
  const d = s.data
  const [c, setC] = useState<CompanyDraft>(d.company ?? EMPTY)
  const set = (k: keyof CompanyDraft, v: string) => setC((o) => ({ ...o, [k]: ['locations', 'roles', 'benefits'].includes(k) ? list(v) : v }))

  const read = () =>
    watch(c.website ? `Reading ${c.website.replace(/^https?:\/\//, '')}` : `Looking up ${c.name || 'your company'}`, async () => {
      const r = await call<{ company: Record<string, unknown>; how: string; from_site: boolean }>('POST', `${W}/read-site`, { name: c.name, url: c.website }, 90000)
      const k = r.company
      const arr = (v: unknown) => (Array.isArray(v) ? v.map(String) : typeof v === 'string' && v ? [v] : [])
      const roles = c.roles.length ? c.roles : arr(k.roles)
      const next: CompanyDraft = {
        ...c, name: String(k.name || c.name), industry: String(k.industry || c.industry), locations: arr(k.locations).length ? arr(k.locations) : c.locations,
        tone: String(k.tone || c.tone), benefits: arr(k.benefits).length ? arr(k.benefits) : c.benefits, employment_model: String(k.employment_model || c.employment_model),
        offer: String(k.offer || ''), roles,
      }
      setC(next)
      save({ company: next, read: true, how: r.how })
      return [
        `Name: ${next.name}`, next.industry && `Industry: ${next.industry}`, next.locations.length && `Cities: ${next.locations.join(', ')}`,
        next.offer && `What you do: ${next.offer}`, next.tone && `How you talk: ${next.tone}`, next.benefits.length && `Benefits: ${next.benefits.slice(0, 4).join(', ')}`,
        r.from_site ? 'Read from your website' : c.website ? `Could not read the website (${r.how}), used what Findr already knows` : (k.industry ? 'From what Findr already knows about you' : 'No website, so please fill in the rest on the next screen'),
        roles.length && `Roles: ${roles.join(', ')}`,
      ].filter(Boolean) as string[]
    })

  const next = async () => {
    if (!c.name.trim()) return setError('Please type your company name, or skip this step.')
    if (!d.read) return read()
    try {
      await call('POST', `${W}/company`, {
        ...c, notes: c.roles.length ? `Roles we hire: ${c.roles.join(', ')}` : undefined,
      })
      save({ company: c }, 2)
    } catch (e) {
      setError((e as Error).message)
    }
  }
  nextRef.current = next
  useEffect(() => { if (d.demo && !d.read && c.name) read() }, []) // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <>
      <Head step={1} title={d.read ? 'What we understood' : 'Your company'} lead={d.read ? 'Fix anything that is wrong. This is how Findr will talk about you.' : 'Findr reads your website so you do not have to explain everything.'} />
      <div className="ow__form">
        <Field label="Company name"><input className="hx-input" value={c.name} onChange={(e) => set('name', e.target.value)} placeholder="Flinkbox Lieferdienst" autoFocus /></Field>
        <Field label="Website" example={ex?.website ? () => set('website', ex.website) : undefined}><input className="hx-input" value={c.website} onChange={(e) => set('website', e.target.value)} placeholder="flinkbox.at" /></Field>
        {d.read && (
          <>
            <Field label="Industry"><input className="hx-input" value={c.industry} onChange={(e) => set('industry', e.target.value)} placeholder="Food delivery" /></Field>
            <Field label="Cities"><input className="hx-input" value={c.locations.join(', ')} onChange={(e) => set('locations', e.target.value)} placeholder="Singapore, Wien" /></Field>
            <Field label="Roles you hire"><input className="hx-input" value={c.roles.join(', ')} onChange={(e) => set('roles', e.target.value)} placeholder="Riders, dispatchers" /></Field>
            <Field label="How you talk"><input className="hx-input" value={c.tone} onChange={(e) => set('tone', e.target.value)} placeholder="Friendly, short, informal" /></Field>
            <Field label="Benefits"><input className="hx-input" value={c.benefits.join(', ')} onChange={(e) => set('benefits', e.target.value)} placeholder="E-bike, free meals" /></Field>
            <Field label="How people work for you">
              <select className="hx-select" value={c.employment_model} onChange={(e) => set('employment_model', e.target.value)}>
                {MODELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </Field>
          </>
        )}
      </div>
      {d.read ? <button className="hx-btn hx-btn--ghost" onClick={read}><Sparkles size={16} />Read again</button>
        : <button className="hx-btn hx-btn--primary" onClick={read} disabled={!c.name && !c.website}><Sparkles size={16} />Read my website</button>}
      {!d.read && <button className="hx-btn hx-btn--ghost ow__inline" onClick={() => { save({ company: c, read: true }); go(1) }}>No website, fill in by hand</button>}
    </>
  )
}

function Field({ label, children, example }: { label: string; children: ReactNode; example?: () => void }) {
  return (
    <label className="hx-field">
      <span className="hx-label ow__label">{label}{example && <button type="button" className="hx-btn hx-btn--ghost ow__example" onClick={(e) => { e.preventDefault(); example() }}>Use example</button>}</span>
      {children}
    </label>
  )
}

/** Example values for every field, all pointing at the local demo company in demo/ (GET /api/demo/examples). */
type Examples = { website: string; database: string; sheet: string; mcp: string; staff_csv: string; slack_webhook_url: string; slack_ui?: string; sender?: string; smtp?: Mail_ | null; imap?: Mail_ | null }
type Mail_ = { host: string; port: number; user?: string; password?: string }
let examplesCache: Promise<Examples | null> | null = null
function useExamples(): Examples | null {
  const [ex, setEx] = useState<Examples | null>(null)
  useEffect(() => { (examplesCache ??= call<Examples>('GET', '/api/demo/examples').catch(() => null)).then(setEx) }, [])
  return ex
}

/** Example config per connector kind, keyed like the connector fields. */
function exampleFor(kind: string, ex: Examples | null): Record<string, string> | null {
  if (!ex) return null
  const m = ex.imap, o = ex.smtp
  const by: Record<string, Record<string, string> | null> = {
    database: { name: 'Flinkbox database', url: ex.database },
    sheet: { name: 'Flinkbox shift sheet', url: ex.sheet },
    mcp: { name: 'Findr search (MCP)', url: ex.mcp },
    slack: { name: 'Flinkbox Slack', url: ex.slack_webhook_url },
    email: o ? {
      name: 'Flinkbox jobs inbox', smtp_host: o.host, smtp_port: String(o.port), from_addr: ex.sender ?? '', user: o.user ?? ex.sender ?? '', secret: o.password ?? '',
      ...(m ? { imap_host: m.host, imap_port: String(m.port) } : {}),
    } : null,
  }
  return by[kind] ?? null
}

/* ---------- 2 Connect data ---------- */

type Kind = { label: string; status: string; fields: { key: string; label: string; example?: string; secret?: boolean }[]; note: string }
const TILES: { kind: string; name: string; what: string; icon: typeof Database }[] = [
  { kind: 'database', name: 'Database', what: 'Read-only, we never change anything', icon: Database },
  { kind: 'sheet', name: 'Sheet or CSV', what: 'A link to a spreadsheet', icon: FileSpreadsheet },
  { kind: 'email', name: 'E-mail', what: 'Applications in your inbox', icon: Mail },
  { kind: 'slack', name: 'Slack', what: 'Where your team talks', icon: MessageSquare },
  { kind: 'webhook', name: 'Company system', what: 'Your system sends us data', icon: Webhook },
  { kind: 'mcp', name: 'MCP server', what: 'Tools our agents can use', icon: Server },
]

function Connect({ s, save, go, watch, nextRef }: P) {
  const d = s.data
  const [kinds, setKinds] = useState<Record<string, Kind>>({})
  const [open, setOpen] = useState('')
  const [form, setForm] = useState<Record<string, string>>({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const connected = d.connected ?? []
  const ex = useExamples()
  const [slack, setSlack] = useState<{ id: string; note: string } | null>(null)
  const [staffUrl, setStaffUrl] = useState('')
  const [staff, setStaff] = useState('')
  useEffect(() => { call<Record<string, Kind>>('GET', '/api/suche/connect/kinds').then(setKinds).catch(() => {}) }, [])

  const region = d.company?.locations?.[0] ?? ''
  const find = () =>
    watch('Looking through your data', async () => {
      const ran = await call('POST', '/api/suche/insights/run', { region, connection_id: d.connection_id ?? '' }, 20000).then(() => true, () => false)
      for (let i = 0; ran && i < 45; i++) {
        const st = await call<{ running: boolean }>('GET', '/api/suche/insights/status').catch(() => ({ running: false }))
        if (!st.running) break
        await new Promise((r) => setTimeout(r, 1500))
      }
      const found = await either(() => call<Insight[]>('GET', '/api/suche/insights'), () => call<Insight[]>('GET', `${W}/insights`))
      const items = Array.isArray(found) && found.length ? found : await call<Insight[]>('GET', `${W}/insights`)
      save({ insights: items }, 3)
      return items.slice(0, 6).map((i) => i.title + (i.region && !i.title.includes(i.region) ? ` (${i.region})` : ''))
    })

  const demo = async () => {
    setBusy('demo'); setErr('')
    try {
      type Conn = { id: string; name: string; status: string; note: string }
      const c = d.db_url
        ? await call<Conn>('POST', '/api/suche/connect', { kind: 'database', name: `${d.company?.name || 'Demo'} database`, config: { url: d.db_url }, region }, 90000)
        : (await call<{ connection: Conn }>('POST', '/api/suche/connect/demo', {}, 90000)).connection
      if (c.status !== 'ok') throw new Error(c.note)
      save({ connected: [...connected, c.name], connection_id: c.id })
    } catch (e) { setErr((e as Error).message) }
    setBusy('')
  }
  const add = async (kind: string) => {
    setBusy(kind); setErr('')
    try {
      if (kind === 'webhook') {
        save({ connected: [...connected, 'Company system (webhook)'] })
      } else {
        const name = form.name || TILES.find((t) => t.kind === kind)!.name
        const { name: _n, ...config } = form
        const c = await call<{ id: string; name: string; status: string; note: string }>('POST', '/api/suche/connect', { kind, name, config, region }, 60000)
        if (c.status === 'error') throw new Error(c.note)
        save({ connected: [...connected, c.name] })
        if (kind === 'slack') { setSlack({ id: c.id, note: c.note }); setForm({}); setBusy(''); return }
      }
      setOpen(''); setForm({})
    } catch (e) { setErr((e as Error).message) }
    setBusy('')
  }
  const slackTest = async () => {
    if (!slack) return
    setBusy('slacktest'); setErr('')
    try {
      const c = await call<{ status: string; note: string }>('POST', `/api/suche/connect/${slack.id}/test`, {}, 60000)
      if (c.status === 'error') throw new Error(c.note)
      setSlack({ ...slack, note: c.note })
    } catch (e) { setErr((e as Error).message) }
    setBusy('')
  }
  const importStaff = async () => {
    setBusy('staff'); setErr(''); setStaff('')
    try {
      const r = await call<{ added: number; total: number; checked: number; matches: { candidate: string; flag: string }[] }>('POST', '/api/suche/staff/import-url', { url: staffUrl }, 60000)
      const known = r.matches.length ? `: ${r.matches.slice(0, 3).map((m) => `${m.candidate} (${m.flag === 'already_employed' ? 'works here' : 'former employee'})`).join(', ')}` : ''
      setStaff(`${r.added} people imported, ${r.total} on the list. Checked ${r.checked} candidates, ${r.matches.length} already known${known}.`)
      save({ connected: [...connected.filter((n) => n !== 'Staff list'), 'Staff list'] })
    } catch (e) { setErr((e as Error).message) }
    setBusy('')
  }
  nextRef.current = () => (connected.length ? find() : go(3))
  const hook = `${location.origin}/hooks/in/${(d.company?.name || 'company').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')}`

  return (
    <>
      <Head step={2} title="Connect your data" lead="The more Findr sees, the better it knows whom you need and when. Everything is read-only." />
      <div className="ow__row">
        <button className={`hx-btn${connected.length ? '' : ' hx-btn--primary'}`} onClick={demo} disabled={!!busy}>{busy === 'demo' ? <span className="hx-spinner" /> : <Database size={16} />}Use demo database</button>
        {connected.length > 0 && <button className="hx-btn hx-btn--primary" onClick={find}><Sparkles size={16} />Find insights in {connected.length} source{connected.length > 1 ? 's' : ''}</button>}
      </div>
      {err && <Problem text={err} />}
      {connected.length > 0 && <div className="ow__chips">{connected.map((n, i) => <span key={i} className="hx-badge" data-tone="ok">{n}</span>)}</div>}
      <div className="ow__tiles">
        {TILES.map((t) => {
          const k = kinds[t.kind]
          const soon = t.kind !== 'webhook' && k?.status === 'coming_soon'
          return (
            <div key={t.kind} className="ow__tile" data-open={open === t.kind || undefined}>
              <button className="ow__tilehead" onClick={() => setOpen(open === t.kind ? '' : t.kind)} disabled={soon}>
                <t.icon size={20} /><span className="hx-cell-lines"><b>{t.name}</b><span className="hx-cell-sub">{soon ? 'Coming soon' : t.what}</span></span>
              </button>
              {open === t.kind && (
                <div className="ow__tilebody">
                  {t.kind === 'webhook' ? (
                    <><span className="hx-cell-sub">Send JSON to this address. Field mapping is in Integrations.</span><CopyLine text={hook} /></>
                  ) : (
                    <>
                      {exampleFor(t.kind, ex) && <button type="button" className="hx-btn hx-btn--ghost ow__example" onClick={() => setForm({ ...form, ...exampleFor(t.kind, ex)! })}>Use example for all fields</button>}
                      <Field label="Name"><input className="hx-input" value={form.name ?? ''} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder={t.name} /></Field>
                      {(k?.fields ?? []).map((f) => (
                        <Field key={f.key} label={f.label} example={exampleFor(t.kind, ex)?.[f.key] ? () => setForm({ ...form, [f.key]: exampleFor(t.kind, ex)![f.key] }) : undefined}>
                          <input className="hx-input" type={f.secret ? 'password' : 'text'} value={form[f.key] ?? ''} placeholder={f.example ?? ''} onChange={(e) => setForm({ ...form, [f.key]: e.target.value })} />
                        </Field>
                      ))}
                    </>
                  )}
                  <button className="hx-btn hx-btn--primary" onClick={() => add(t.kind)} disabled={!!busy}>{busy === t.kind ? <span className="hx-spinner" /> : <Plug size={16} />}{t.kind === 'webhook' ? 'Done' : 'Connect and test'}</button>
                  {t.kind === 'slack' && slack && (
                    <div className="ow__row">
                      <span className="hx-badge" data-tone="ok">Connected</span><span className="hx-cell-sub">{slack.note}</span>
                      <button className="hx-btn" onClick={slackTest} disabled={!!busy}>{busy === 'slacktest' ? <span className="hx-spinner" /> : <MessageSquare size={16} />}Send test</button>
                      {ex?.slack_ui && <a className="hx-btn hx-btn--ghost" href={ex.slack_ui} target="_blank" rel="noreferrer">Open Slack sandbox</a>}
                    </div>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
      <Field label="Staff list (CSV)" example={ex?.staff_csv ? () => setStaffUrl(ex.staff_csv) : undefined}>
        <div className="ow__row">
          <input className="hx-input ow__grow" value={staffUrl} onChange={(e) => setStaffUrl(e.target.value)} placeholder="https://…/staff.csv with name, email, phone, status" />
          <button className="hx-btn" onClick={importStaff} disabled={!!busy || !staffUrl}>{busy === 'staff' ? <span className="hx-spinner" /> : <FileSpreadsheet size={16} />}Import and check</button>
        </div>
      </Field>
      {staff && <span className="hx-cell-sub">{staff}</span>}
    </>
  )
}

function CopyLine({ text }: { text: string }) {
  const [done, setDone] = useState(false)
  return (
    <div className="ow__copy">
      <code>{text}</code>
      <button className="hx-btn hx-btn--ghost" onClick={() => navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500) })}>
        {done ? <Check size={16} /> : <Copy size={16} />}{done ? 'Copied' : 'Copy'}
      </button>
    </div>
  )
}

/* ---------- 3 Questions ---------- */

function Questions({ s, save, go, watch, setError, nextRef }: P) {
  const d = s.data
  const qs = d.questions ?? []
  const [answers, setAnswers] = useState<Record<string, string>>(d.answers ?? {})
  const ask = () =>
    watch('Thinking of a few questions', async () => {
      const r = await call<{ questions: Question[]; by: string }>('POST', `${W}/questions`, { company: d.company?.name ?? '', fields: d.company ?? {}, insights: d.connected?.length ? d.insights ?? [] : [] }, 60000)
      save({ questions: r.questions })
      return r.questions.map((q) => q.text)
    })
  useEffect(() => { if (!qs.length) ask() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  nextRef.current = async () => {
    try {
      await call('POST', `${W}/answers`, { company: d.company?.name ?? '', answers: qs.map((q) => ({ text: q.text, answer: answers[q.key] ?? '' })) })
      save({ answers }, 4)
    } catch (e) { setError((e as Error).message) }
  }
  return (
    <>
      <Head step={3} title="A few questions" lead="Tap an answer or type your own. Skip what you do not know." />
      {!qs.length && <button className="hx-btn hx-btn--primary" onClick={ask}><Sparkles size={16} />Ask me</button>}
      <div className="ow__qs">
        {qs.map((q) => (
          <div key={q.key} className="ow__q">
            <b>{q.text}</b>
            <div className="ow__chips">
              {q.chips.map((c) => (
                <button key={c} className="hx-chip" aria-pressed={answers[q.key] === c} onClick={() => setAnswers({ ...answers, [q.key]: answers[q.key] === c ? '' : c })}>{c}</button>
              ))}
            </div>
            <input className="hx-input" placeholder="Or type your answer" value={q.chips.includes(answers[q.key] ?? '') ? '' : answers[q.key] ?? ''} onChange={(e) => setAnswers({ ...answers, [q.key]: e.target.value })} />
          </div>
        ))}
      </div>
      {qs.length > 0 && <button className="hx-btn hx-btn--ghost ow__inline" onClick={() => go(4)}>Skip questions</button>}
    </>
  )
}

/* ---------- 4 Keys ---------- */

type KeyRow = { id: string; label: string; what: string; set: boolean }

function Keys({ go, nextRef }: P) {
  const [rows, setRows] = useState<KeyRow[] | null>(null)
  const [vals, setVals] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const load = () => call<{ keys: KeyRow[] }>('GET', `${W}/keys`).then((r) => setRows(r.keys)).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])
  const put = async (id: string) => {
    try { await call('POST', `${W}/keys`, { id, value: vals[id] }); setVals({ ...vals, [id]: '' }); load() } catch (e) { setErr((e as Error).message) }
  }
  nextRef.current = () => go(5)
  return (
    <>
      <Head step={4} title="Keys and access" lead="These let Findr think, read the web, find people and hold video calls. Keys stay on the server, we never show them." />
      {err && <Problem text={err} retry={load} />}
      {!rows && !err && <div className="hx-skeleton ow__ghost" />}
      <ul className="ow__keys">
        {rows?.map((k) => (
          <li key={k.id}>
            <KeyRound size={18} />
            <span className="hx-cell-lines"><b>{k.label}</b><span className="hx-cell-sub">{k.what}</span></span>
            {k.set ? <span className="hx-badge" data-tone="ok"><Lock size={12} />Set</span> : (
              <span className="ow__row">
                <span className="hx-badge" data-tone="warning">Missing</span>
                <input className="hx-input" type="password" autoComplete="off" placeholder="Paste key" value={vals[k.id] ?? ''} onChange={(e) => setVals({ ...vals, [k.id]: e.target.value })} />
                <button className="hx-btn" onClick={() => put(k.id)} disabled={!vals[k.id]}>Save</button>
              </span>
            )}
          </li>
        ))}
      </ul>
      <Field label="Findr for other agents (MCP)"><CopyLine text={`${location.origin}/mcp/`} /></Field>
    </>
  )
}

/* ---------- 5 Budget & rules ---------- */

function Rules({ s, save, setError, nextRef }: P) {
  const d = s.data
  const regions = d.company?.locations?.length ? d.company.locations.slice(0, 4) : ['Singapore']
  const [r, setR] = useState(d.rules ?? { budgets: Object.fromEntries(regions.map((x) => [x, 500])), threshold: 200, mandates: true })
  nextRef.current = async () => {
    try { await call('POST', `${W}/rules`, r); save({ rules: r }, 6) } catch (e) { setError((e as Error).message) }
  }
  return (
    <>
      <Head step={5} title="Money and rules" lead="Findr spends small amounts on its own. Anything bigger, it asks you first." />
      <div className="ow__form">
        {regions.map((x) => (
          <Field key={x} label={`Monthly budget for ${x}`}>
            <span className="ow__range">
              <input type="range" min={0} max={3000} step={50} value={r.budgets[x] ?? 0} onChange={(e) => setR({ ...r, budgets: { ...r.budgets, [x]: +e.target.value } })} />
              <b>€{(r.budgets[x] ?? 0).toLocaleString('en')}</b>
            </span>
          </Field>
        ))}
        <Field label="Ask me before spending more than">
          <span className="ow__range">
            <input type="range" min={0} max={1000} step={25} value={r.threshold} onChange={(e) => setR({ ...r, threshold: +e.target.value })} />
            <b>€{r.threshold}</b>
          </span>
        </Field>
      </div>
      <ul className="ow__rules">
        <li><label><input type="checkbox" checked={r.mandates} onChange={(e) => setR({ ...r, mandates: e.target.checked })} />Agents may decide small things alone when I always agreed before</label></li>
        <li><label><input type="checkbox" checked disabled /><Lock size={14} />Never without me: hiring someone</label></li>
        <li><label><input type="checkbox" checked disabled /><Lock size={14} />Never without me: contracts</label></li>
      </ul>
    </>
  )
}

/* ---------- 6 First goal ---------- */

function GoalStep({ s, save, setError, nextRef }: P) {
  const d = s.data
  const ideas = (d.insights ?? []).map((i) => i.suggested_goal).filter(Boolean).slice(0, 3) as NonNullable<Insight['suggested_goal']>[]
  const region = d.company?.locations?.[0] ?? 'Singapore'
  const role = d.company?.roles?.[0] ?? 'riders'
  const fallback = [`Find 10 ${role} in ${region} for evenings and weekends from January`]
  const cards = [...new Set([...ideas.map((g) => g.text), ...fallback, `Build a pool of on-call ${role} in ${region} for busy weekends`])].slice(0, 3)
  const [goal, setGoal] = useState(d.goal ?? cards[0])
  nextRef.current = () => (goal.trim().length < 5 ? setError('Write your first goal as one sentence.') : save({ goal }, 7))
  return (
    <>
      <Head step={6} title="Your first goal" lead="Pick one, or say it in your own words. Findr starts with this." />
      <div className="ow__goals">
        {cards.map((g) => (
          <button key={g} className="ow__goal" aria-pressed={goal === g} onClick={() => setGoal(g)}><Sparkles size={18} />{g}</button>
        ))}
      </div>
      <Field label="Or in your own words"><textarea className="hx-textarea" rows={2} value={goal} onChange={(e) => setGoal(e.target.value)} /></Field>
    </>
  )
}

/* ---------- 7 Launch ---------- */

function Launch({ s, setLeaving, nextRef }: P) {
  const d = s.data
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const start = async () => {
    if (!d.goal) return setErr('Go back one step and pick a first goal.')
    setBusy(true); setErr('')
    try {
      await call('POST', `${W}/launch`, { goal: d.goal, url: d.company?.website ?? '', session_id: s.id }, 20000)
      setLeaving(true)
      setTimeout(() => { location.hash = 'suche' }, still() ? 0 : 1100)
    } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  nextRef.current = start
  const rows: [string, string][] = [
    ['Company', d.company?.name || 'Not set'],
    ['Cities', d.company?.locations?.join(', ') || 'Not set'],
    ['Data', d.connected?.length ? d.connected.join(', ') : 'None yet'],
    ['Findings', d.insights?.length ? `${d.insights.length} found` : 'None yet'],
    ['Answers', `${Object.values(d.answers ?? {}).filter(Boolean).length} given`],
    ['Budget', d.rules ? Object.entries(d.rules.budgets).map(([k, v]) => `${k} €${v}`).join(', ') : 'Default'],
    ['Always asks you', 'Hiring, contracts' + (d.rules ? `, spending over €${d.rules.threshold}` : '')],
    ['First goal', d.goal || 'Not set'],
  ]
  return (
    <>
      <Head step={7} title="Ready" lead="This is what Findr knows. It starts now and tells you when it needs you." />
      <dl className="hx-kv ow__summary">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {err && <Problem text={err} retry={start} />}
      <button className="hx-btn hx-btn--primary hx-btn--lg ow__go" onClick={start} disabled={busy}>{busy ? <span className="hx-spinner" /> : <Rocket size={18} />}Let Findr start</button>
    </>
  )
}
