import { ArrowRight, Bike, CalendarDays, Check, CheckCircle2, Clock, Gift, House, MapPin, Send, Store, Video } from 'lucide-react'
import { useEffect, useState } from 'react'
import './apply.css'

/** Public application page for one open job: `#/apply/<need_id>`, or `#/apply` for the newest open one.
 * After sending, `#/apply/<need_id>/<application_id>` shows that person where they stand. */

export type Job = {
  need_id: string; role: string; title: string; region: string; start: string; open: number; company: string; invented: boolean; wage: string; shifts: string
  benefits: string[]; culture: string; requirements: { key: string; label: string }[]; vehicle: string
}
type State = 'checking' | 'review' | 'invited' | 'interviewed' | 'hired' | 'no' | 'known'
type Application = { id: string; state: State; interview_id: string }

type Lang = 'de' | 'en'
const T = {
  de: {
    locale: 'de-AT', language: 'Sprache', loading: 'Job wird geladen', missing: 'Dieser Job ist nicht mehr offen, oder der Link stimmt nicht.', broken: 'Die Seite lädt gerade nicht. Bitte versuch es noch einmal.',
    open: (n: number) => (n === 1 ? '1 Platz frei' : `${n} Plätze frei`), starts: (d: string) => `Start ab ${d}`, get: 'Was du bekommst', need: 'Was du brauchst', jump: 'Jetzt bewerben',
    apply: 'Deine Bewerbung', name: 'Name', contact: 'E-Mail oder Telefon', vehicle: 'Womit bist du unterwegs?', when: 'Wann hast du Zeit?', true: 'Tipp an, was auf dich zutrifft',
    about: 'Über dich (freiwillig)', aboutHint: 'Zum Beispiel, was du bisher gemacht hast.', consent: 'Ihr dürft mich auch für andere Jobs kontaktieren.',
    send: 'Bewerbung abschicken', sending: 'Wird gesendet', fail: 'Das Senden hat nicht geklappt. Deine Angaben sind noch da, versuch es bitte noch einmal.',
    next: 'Wenn es passt, folgt ein kurzes Video-Interview auf Englisch. Die Fragen stellt eine KI. Wer den Job bekommt, entscheidet ein Mensch.',
    start: 'Video-Interview starten', invented: (c: string) => `${c} ist eine erfundene Firma für diese Demo.`,
    vehicles: ['Fahrrad', 'E-Bike', 'Moped', 'Auto', 'Ich brauche ein Rad'], times: ['Abends', 'Am Wochenende', 'Tagsüber'],
    states: {
      checking: () => ['Wir prüfen deine Bewerbung', 'Deine Bewerbung ist da. Bleib kurz auf dieser Seite, unsere Software schaut sie gerade an.'],
      review: (c: string) => ['Deine Bewerbung ist da', `Jemand von ${c} liest sie und meldet sich bei dir, per E-Mail oder Telefon, wie du es angegeben hast.`],
      invited: () => ['Du bist zum Video-Interview eingeladen', 'Es dauert etwa fünf Minuten und ist auf Englisch. Du brauchst Kamera und Mikrofon.'],
      interviewed: (c: string) => ['Danke für das Interview', `Jetzt entscheidet ein Mensch bei ${c}. Danach melden wir uns bei dir.`],
      hired: (c: string) => ['Du hast den Job', `${c} hat Ja gesagt. Wir melden uns bei dir mit den nächsten Schritten.`],
      no: (c: string) => ['Diesmal passt es leider nicht', `Danke für deine Bewerbung bei ${c}. Für diesen Job geht es leider nicht weiter. Alles Gute für deine Suche.`],
      known: () => ['Du hast dich schon beworben', 'Deine erste Bewerbung ist bei uns. Du musst nichts weiter tun.'],
    } satisfies Record<State, (c: string) => string[]>,
    ai: 'Die Fragen stellt eine KI, kein Mensch. Das Ergebnis liest ein Mensch und entscheidet.',
  },
  en: {
    locale: 'en-GB', language: 'Language', loading: 'Loading the job', missing: 'This job is no longer open, or the link is wrong.', broken: 'The page did not load. Please try again.',
    open: (n: number) => (n === 1 ? '1 place open' : `${n} places open`), starts: (d: string) => `Starts ${d}`, get: 'What you get', need: 'What you need', jump: 'Apply now',
    apply: 'Your application', name: 'Name', contact: 'Email or phone', vehicle: 'How do you get around?', when: 'When can you work?', true: 'Tap what is true for you',
    about: 'About you (optional)', aboutHint: 'For example, what you have worked as before.', consent: 'You may also contact me about other jobs.',
    send: 'Send application', sending: 'Sending', fail: 'Sending did not work. Your answers are still here, please try again.',
    next: 'If it looks like a fit, a short video interview in English comes next. An AI asks the questions. A person decides who gets the job.',
    start: 'Start video interview', invented: (c: string) => `${c} is an invented company, made for this demo.`,
    vehicles: ['Bike', 'E-bike', 'Moped', 'Car', 'I need a bike'], times: ['Evenings', 'Weekends', 'Daytime'],
    states: {
      checking: () => ['Checking your application', 'We got it. Stay on this page for a moment while our software looks at it.'],
      review: (c: string) => ['We got your application', `Someone at ${c} will read it and get in touch by the email or phone you gave us.`],
      invited: () => ['You are invited to a video interview', 'It takes about five minutes and is in English. You need your camera and microphone.'],
      interviewed: (c: string) => ['Thanks for the interview', `Now a person at ${c} decides. After that we will get in touch with you.`],
      hired: (c: string) => ['You got the job', `${c} said yes. We will get in touch about the next steps.`],
      no: (c: string) => ['It is not a match this time', `Thank you for applying to ${c}. We can't take your application further for this job. Good luck with your search.`],
      known: () => ['You have already applied', 'We have your first application. There is nothing else you need to do.'],
    } satisfies Record<State, (c: string) => string[]>,
    ai: 'An AI asks the questions, not a person. A person reads the result and decides.',
  },
}
type Words = (typeof T)[Lang]

/** What the form tells the checker about vehicle and times, in the order of `vehicles` and `times`. */
const RIDES = ['Has an own bike', 'Has an own e-bike', 'Rides a moped', 'Drives a car', 'Would need to borrow a bike']
const TIMES = ['evenings', 'weekends', 'daytime']
/** The checker looks for these words when it ticks off a must-have without Grok. */
const said = (need: string) => (/\b18\b/.test(need) ? '18 years or older' : /allowed to work|work permit/i.test(need) ? 'allowed to work in Austria, work permit is fine' : need)
const isBike = (need: string) => /\be?-?bike\b/i.test(need)

const VERDICT_WAIT_MS = 45_000
const LANG = 'findr-apply-lang'

function useJob(needId: string, lang: Lang) {
  const [job, setJob] = useState<Job | null>(null)
  const [error, setError] = useState<'' | 'missing' | 'broken'>('')
  useEffect(() => {
    let gone = false
    fetch(`/api/suche/inbound/job?${new URLSearchParams({ need_id: needId, lang })}`)
      .then(async (r) => { if (!gone) { if (r.ok) { setJob(await r.json()); setError('') } else setError(r.status === 404 ? 'missing' : 'broken') } })
      .catch(() => { if (!gone) setError('broken') })
    return () => { gone = true }
  }, [needId, lang])
  return { job, error }
}

export default function Apply() {
  const [needId = '', applicationId = ''] = location.hash.replace(/^#\/apply\/?/, '').split('?')[0].split('/')
  const [lang, setLang] = useState<Lang>(sessionStorage.getItem(LANG) === 'de' ? 'de' : 'en')
  const t = T[lang]
  const { job, error } = useJob(needId, lang)
  useEffect(() => { document.title = job ? `${job.title}, ${job.company || 'Findr'}` : 'Findr' }, [job])
  useEffect(() => { scrollTo(0, 0) }, [applicationId])
  const pick = (l: Lang) => { sessionStorage.setItem(LANG, l); setLang(l) }

  return (
    <main className="apply" lang={lang}>
      <header className="apply__top">
        <b>{job?.company || 'Findr'}</b>
        <div className="apply__lang" role="group" aria-label={t.language}>
          <button aria-pressed={lang === 'en'} aria-label="English" onClick={() => pick('en')}>EN</button>
          <button aria-pressed={lang === 'de'} aria-label="Deutsch" onClick={() => pick('de')}>DE</button>
        </div>
      </header>
      {error ? <p className="hx-ink-2">{t[error]}</p>
        : !job ? <p className="hx-row hx-ink-2"><span className="hx-spinner" />{t.loading}</p>
        : applicationId ? <Outcome key={applicationId} id={applicationId} company={job.company || 'Findr'} t={t} />
        : <div className="apply__cols"><Ad job={job} t={t} /><Form job={job} t={t} /></div>}
      {job?.invented && <footer className="apply__foot">{t.invented(job.company)}</footer>}
    </main>
  )
}

function Ad({ job, t }: { job: Job; t: Words }) {
  const [, pay = '', rest = job.wage] = job.wage.match(/^(€\s?[\d.,]+(?: to €\s?[\d.,]+)?|[\d.,]+(?: bis [\d.,]+)?\s?€)\s+(.*)$/) ?? []
  const start = new Date(`${job.start}T12:00`)
  return (
    <section className="apply__job">
      <h1>{job.title}</h1>
      {job.vehicle === 'bike' && <div className="apply__ride" aria-hidden="true"><Store size={22} /><i /><Bike size={34} /><i /><House size={22} /></div>}
      {job.wage && <p className="apply__pay">{pay && <b>{pay}</b>}<span>{rest}</span></p>}
      <ul className="apply__list">
        <li><MapPin size={18} />{job.region}{job.open > 0 && `, ${t.open(job.open)}`}</li>
        {job.shifts && <li><Clock size={18} />{job.shifts}</li>}
        {!Number.isNaN(+start) && <li><CalendarDays size={18} />{t.starts(start.toLocaleDateString(t.locale, { day: 'numeric', month: 'long', year: 'numeric' }))}</li>}
      </ul>
      <a className="hx-btn hx-btn--primary apply__jump" href="#form" onClick={(e) => { e.preventDefault(); document.getElementById('apply-form')?.scrollIntoView() }}>{t.jump}<ArrowRight size={18} /></a>
      {job.benefits.length > 0 && <><h2>{t.get}</h2><ul className="apply__list">{job.benefits.map((b) => <li key={b}><Gift size={18} />{b}</li>)}</ul></>}
      {job.requirements.length > 0 && <><h2>{t.need}</h2><ul className="apply__list">{job.requirements.map((r) => <li key={r.key}><Check size={18} />{r.label}</li>)}</ul></>}
      {job.culture && <p className="hx-ink-2">{job.culture}</p>}
    </section>
  )
}

function Form({ job, t }: { job: Job; t: Words }) {
  const [busy, setBusy] = useState(false)
  const [fail, setFail] = useState(false)
  const rides = job.vehicle === 'bike'
  const musts = job.requirements.filter((r) => !(rides && isBike(r.key)))
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const f = new FormData(e.currentTarget)
    const get = (k: string) => String(f.get(k) ?? '').trim()
    const times = f.getAll('when').join(', ')
    const confirmed = f.getAll('must').map(String).map(said).join(', ')
    const text = [get('vehicle') && `${get('vehicle')}.`, times && `Can work: ${times}.`, confirmed && `Confirms: ${confirmed}.`, get('about')].filter(Boolean).join(' ')
    setBusy(true)
    setFail(false)
    try {
      const r = await fetch('/api/suche/inbound/application', {
        method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ name: get('name'), contact: get('contact'), role: job.role, region: job.region, text, source: 'Findr job page (QR)', need_id: job.need_id, other_jobs: f.get('other') === 'on' }),
      })
      if (!r.ok) throw new Error(String(r.status))
      const { id } = await r.json() as Application
      location.hash = `#/apply/${job.need_id}/${id}`
    } catch {
      setFail(true)
      setBusy(false)
    }
  }
  return (
    <form className="apply__form" id="apply-form" onSubmit={submit}>
      <h2>{t.apply}</h2>
      <label className="hx-field"><span className="hx-label">{t.name}</span><input className="hx-input" name="name" required autoComplete="name" /></label>
      <label className="hx-field"><span className="hx-label">{t.contact}</span><input className="hx-input" name="contact" required autoComplete="email" autoCapitalize="none" /></label>
      {rides && <Choices legend={t.vehicle}>{t.vehicles.map((v, i) => <label key={RIDES[i]}><input type="radio" name="vehicle" value={RIDES[i]} required />{v}</label>)}</Choices>}
      <Choices legend={t.when}>{t.times.map((v, i) => <label key={TIMES[i]}><input type="checkbox" name="when" value={TIMES[i]} />{v}</label>)}</Choices>
      {musts.length > 0 && <Choices legend={t.true}>{musts.map((r) => <label key={r.key}><input type="checkbox" name="must" value={r.key} />{r.label}</label>)}</Choices>}
      <label className="hx-field"><span className="hx-label">{t.about}</span><textarea className="hx-textarea" name="about" rows={3} maxLength={350} placeholder={t.aboutHint} /></label>
      <label className="hx-check apply__consent"><input type="checkbox" name="other" />{t.consent}</label>
      {fail && <p className="apply__fail" role="alert">{t.fail}</p>}
      <button className="hx-btn hx-btn--primary apply__send" disabled={busy}>{busy ? <><span className="hx-spinner" />{t.sending}</> : <>{t.send}<Send size={18} /></>}</button>
      <p className="apply__next"><Video size={18} />{t.next}</p>
    </form>
  )
}

function Choices({ legend, children }: { legend: string; children: React.ReactNode }) {
  return <fieldset className="apply__choices"><legend className="hx-label">{legend}</legend>{children}</fieldset>
}

/** Asks the server where this application stands: often while the checker reads, then now and then, since a person may decide later. */
function useApplication(id: string) {
  const [now, setNow] = useState<Application | null>(null)
  const [error, setError] = useState<'' | 'missing'>('')
  const waiting = !now || now.state === 'checking'
  useEffect(() => {
    let timer = 0, gone = false
    const ask = async () => {
      const r = await fetch(`/api/suche/inbound/application/${encodeURIComponent(id)}`).catch(() => null)
      if (gone) return
      if (r?.ok) setNow(await r.json())
      if (r?.status === 404) return setError('missing')
      timer = window.setTimeout(ask, waiting ? 1500 : 8000)
    }
    ask()
    return () => { gone = true; clearTimeout(timer) }
  }, [id, waiting])
  return { now, error }
}

function Outcome({ id, company, t }: { id: string; company: string; t: Words }) {
  const { now, error } = useApplication(id)
  const [late, setLate] = useState(false)
  useEffect(() => { const timer = setTimeout(() => setLate(true), VERDICT_WAIT_MS); return () => clearTimeout(timer) }, [])
  if (error) return <p className="hx-ink-2">{t.missing}</p>
  const state = (now?.state ?? 'checking') === 'checking' && late ? 'review' : now?.state ?? 'checking'
  const [title, line] = t.states[state](company)
  return (
    <section className="apply__done" aria-live="polite">
      {state === 'checking' ? <span className="hx-spinner apply__spin" /> : state === 'invited' ? <Video size={40} className="apply__ok" /> : state !== 'no' && <CheckCircle2 size={40} className="apply__ok" />}
      <h1>{title}</h1>
      <p>{line}</p>
      {state === 'invited' && <>
        <p className="apply__ai">{t.ai}</p>
        <a className="hx-btn hx-btn--primary apply__go" href={`#/call/${now!.interview_id}`}><Video size={20} />{t.start}</a>
      </>}
    </section>
  )
}
