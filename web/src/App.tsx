import Tour, { startTour } from './tour'
import { Fragment, Suspense, lazy, useEffect, useRef, useState } from 'react'
import { Armchair, KanbanSquare, Database, LayoutDashboard, Map, Menu, Moon, Presentation, RotateCcw, Search, Sun, TrendingUp, Video, Plug, Code2, Settings as Cog, X } from 'lucide-react'
import { useItems } from './api'
import { useLive, type Overview } from './slices/management/data'
import { STORY_KEY, useStory } from './slices/Story'
import { setDark, toggleDark, useDark } from './theme'
import Keys, { useKeys, type Entry } from './keys'
import { swap } from './motion'
import FindrLogo from './brand/FindrLogo'
import { SetupLink } from './onboarding'
import useApplicationFeed from './slices/apply/useApplicationFeed'
import Progress from './progress/Progress'

const ActivityMap = lazy(() => import('./slices/ActivityMap'))
const Auswertung = lazy(() => import('./slices/Auswertung'))
const Buero = lazy(() => import('./slices/Buero'))
const Gespraech = lazy(() => import('./slices/Gespraech'))
const Management = lazy(() => import('./slices/Management'))
const Pipeline = lazy(() => import('./slices/Pipeline'))
const Suche = lazy(() => import('./slices/Suche'))
const SucheHub = lazy(() => import('./slices/SucheHub'))
const SucheIntegrations = lazy(() => import('./slices/SucheIntegrations'))
const Developers = lazy(() => import('./slices/Developers'))
const Settings = lazy(() => import('./slices/Settings'))
const Wizard = lazy(() => import('./onboarding/Wizard'))
const Apply = lazy(() => import('./slices/apply/Apply'))
const CallPage = lazy(() => import('./slices/gespraech/CallPage'))

/** Old links keep working: `#management…` is Organization, `#entscheiden…` is its Decisions tab, `#buero` is Board. */
function canonical(hash: string) {
  if (hash.startsWith('#management')) return hash.replace('#management', '#organization')
  if (hash.startsWith('#entscheiden')) return hash.replace('#entscheiden', '#organization/decisions')
  if (hash === '#buero' || hash.startsWith('#buero/') || hash.startsWith('#buero?')) return `#board${hash.slice('#buero'.length)}`
  return hash
}
if (canonical(location.hash) !== location.hash) history.replaceState(null, '', canonical(location.hash))

const pages = [
  { path: 'organization', name: 'Dashboard', icon: LayoutDashboard, key: 'm', Page: Management },
  { path: 'map', name: 'Map', icon: Map, key: 'p', Page: ActivityMap },
  { path: 'auswertung', name: 'Forecast', icon: TrendingUp, key: 'f', Page: Auswertung },
  { path: 'pipeline', name: 'Pipeline', icon: KanbanSquare, key: 'l', Page: Pipeline },
  { path: 'suche', name: 'Taking action', icon: Search, key: 's', Page: Suche },
  { path: 'gespraech', name: 'Interviews', icon: Video, key: 'i', Page: Gespraech },
  { path: 'board', name: 'Team', icon: Armchair, key: 'b', Page: Buero },
  { path: 'data', name: 'Data', icon: Database, key: 'd', Page: SucheHub },
  { path: 'integrations', name: 'Integrations', icon: Plug, key: 'n', Page: SucheIntegrations },
  { path: 'developers', name: 'Developers', icon: Code2, key: 'v', Page: Developers, foot: true },
  { path: 'settings', name: 'Settings', icon: Cog, key: 'e', Page: Settings, foot: true },
]

/** `g` und dann der Buchstabe einer Seite, auf jeder Seite. `a` sind die Entscheidungen, die Ziffern die Abschnitte der offenen Seite. */
const GO = { ...Object.fromEntries(pages.map((p) => [`g ${p.key}`, () => { location.hash = p.path }])), 'g a': () => { location.hash = 'organization/decisions' } }
const sectionKey = (key: string, i: number) => (key === 'decisions' ? 'g a' : `g ${i + 1}`)

async function startOver() {
  await fetch('/api/reset', { method: 'POST' })
  location.hash = 'suche'
  location.reload()
}

const to = (hash: string) => () => { location.hash = hash }
/** Was die Palette überall anbietet; Entscheidungen, Orte und Leute holt sie selbst. */
const paletteEntries = (open: string): Entry[] => [
  ...pages.map((p) => ({ group: 'Pages', name: p.name, key: `g ${p.key}`, run: to(p.path) })),
  ...ORG_TABS.map((t, i) => ({ group: 'Dashboard', name: t.name, key: open === 'organization' || t.key === 'decisions' ? sectionKey(t.key, i) : undefined, run: to(`organization/${t.key}`) })),
  ...SUCHE_AREAS.map((s, i) => ({ group: 'Taking action', name: s.name, key: open === 'suche' ? sectionKey(s.key, i) : undefined, run: to(`suche/${s.key}`) })),
  { group: 'Actions', name: 'Start the story', key: STORY_KEY, run: to('/story') },
  { group: 'Actions', name: 'Demo', note: 'Findr uses itself', key: 'g o', run: startTour },
  { group: 'Actions', name: 'Light or dark', key: 't', run: toggleDark },
  { group: 'Actions', name: 'Leadership kiosk', run: to('organization/kiosk') },
  { group: 'Actions', name: 'Setup', run: to('/welcome') },
  { group: 'Actions', name: 'Start over', run: startOver, confirm: { yes: 'Delete everything and restore the example data', no: 'Never mind, go back' } },
]

/** Alles zurück auf Anfang. Der zweite Klick gilt, der erste fragt nur nach. */
function StartOver() {
  const [state, setState] = useState<'' | 'sure' | 'busy'>('')
  const click = async () => {
    if (state === '') return setState('sure')
    setState('busy')
    await startOver()
  }
  return (
    <button className="rail__dark rail__again" data-sure={state === 'sure' || undefined} disabled={state === 'busy'} onClick={click} onBlur={() => state === 'sure' && setState('')}
      onKeyDown={(e) => e.key === 'Escape' && setState('')} title="Deletes everything entered since the start and brings back the starting data">
      {state === 'busy' ? <span className="hx-spinner" /> : <RotateCcw size={18} />}{state === 'sure' ? 'Delete all?' : 'Start over'}
    </button>
  )
}

/** Same tabs as Dashboard, in the rail. Expansion stays, otherwise hiding the page bar would drop that route. */
const ORG_TABS = [
  { key: 'overview', name: 'Overview' },
  { key: 'future', name: 'Future' },
  { key: 'budget', name: 'Budget' },
  { key: 'directives', name: 'Directives' },
  { key: 'team', name: 'Team chat' },
  { key: 'chief', name: 'Chief Agent' },
  { key: 'decisions', name: 'Decisions' },
  { key: 'offices', name: 'Offices' },
  { key: 'expansion', name: 'Expansion' },
] as const

function orgSection(hash: string) {
  const key = hash.slice('#organization'.length).split('/').filter(Boolean)[0] ?? ''
  if (!key) return 'overview'
  if (key === 'kiosk') return ''
  return ORG_TABS.some((t) => t.key === key) ? key : ''
}

function OrgSections({ hash }: { hash: string }) {
  const overview = useLive<Overview>('overview')
  const counts: Record<string, number> = {
    decisions: overview?.waiting ?? 0,
    directives: overview?.directives.length ?? 0,
    future: overview?.plans.length ?? 0,
  }
  const active = orgSection(hash)
  return (
    <div className="rail__sub" role="group" aria-label="Dashboard">
      {ORG_TABS.map((t, i) => (
        <a key={t.key} data-key={sectionKey(t.key, i)} href={`#organization/${t.key}`} aria-current={active === t.key ? 'true' : undefined}>
          {t.name}
          {counts[t.key] > 0 && <span className={`hx-count${t.key === 'decisions' ? ' hx-count--accent' : ''}`}>{counts[t.key]}</span>}
        </a>
      ))}
    </div>
  )
}

/** Sections already on Taking action. The page has no tab bar, so these only scroll. Hash stays `#suche/…`. */
const SUCHE_AREAS = [
  { key: 'apply', name: 'Apply', text: 'Test as applicant' },
  { key: 'places', name: 'Places', text: 'Places to find people' },
  { key: 'people', name: 'People', text: 'People found' },
  { key: 'competitors', name: 'Competitors', text: 'Competitors in the area' },
  { key: 'autopilot', name: 'Autopilot', text: 'Autopilot' },
  { key: 'channels', name: 'Channels', text: 'Where to advertise' },
  { key: 'found', name: 'Found', text: 'Everything the search found' },
] as const

function sucheSection(hash: string) {
  const key = hash.slice('#suche'.length).split('/').filter(Boolean)[0] ?? ''
  return SUCHE_AREAS.some((s) => s.key === key) ? key : ''
}

function SucheSections({ hash }: { hash: string }) {
  const pools = useItems('pools')
  const people = useItems('candidates')
  const competitors = useItems('competitors')
  const channels = useItems('channels')
  const log = useItems('activities').filter((a) => a.agent === 'suche')
  const found = useItems('assessments')
  const counts: Record<string, number> = {
    places: pools.length, people: people.length, competitors: competitors.length,
    channels: channels.length, log: log.length, found: found.length,
  }
  const active = sucheSection(hash)
  const prev = useRef(active)
  useEffect(() => {
    const from = prev.current
    prev.current = active
    const area = SUCHE_AREAS.find((s) => s.key === active)
    let stop = false
    const run = () => {
      if (stop) return
      const page = document.querySelector('.app > .page')
      if (!page) return
      if (!area) { if (from) page.scrollIntoView({ block: 'start' }); return }
      const node = [...page.querySelectorAll('h2, .hx-panel__title, th')].find((el) => (el.textContent ?? '').includes(area.text))
      ;(node?.closest('.hx-panel, h2') ?? node)?.scrollIntoView({ block: 'start' })
    }
    const a = window.setTimeout(run, 0)
    const b = window.setTimeout(run, 250)
    return () => { stop = true; window.clearTimeout(a); window.clearTimeout(b) }
  }, [active])
  return (
    <div className="rail__sub" role="group" aria-label="Taking action">
      {SUCHE_AREAS.map((s, i) => (
        <a key={s.key} data-key={sectionKey(s.key, i)} href={`#suche/${s.key}`} aria-current={active === s.key ? 'true' : undefined}>
          {s.name}
          {counts[s.key] > 0 && <span className="hx-count">{counts[s.key]}</span>}
        </a>
      ))}
    </div>
  )
}

/** Light or dark for every page. */
function Mode() {
  const dark = useDark()
  return (
    <div className="rail__mode" role="group" aria-label="Light or dark">
      <button data-key={dark ? 't' : undefined} aria-pressed={!dark} onClick={() => setDark(false)} title="Light on every page (t)"><Sun size={16} /><span>Light</span></button>
      <button data-key={dark ? undefined : 't'} aria-pressed={dark} onClick={() => setDark(true)} title="Dark on every page (t)"><Moon size={16} /><span>Dark</span></button>
    </div>
  )
}

/** Toasts for live applications; only inside the manager app, not on the applicant's phone. */
function Feed() {
  useApplicationFeed()
  return null
}

function Wait() {
  return <main className="page"><span className="hx-spinner" /></main>
}

function callId(hash: string) {
  const match = hash.match(/^#\/call\/([^/?#]+)/)
  return match ? match[1] : null
}

export default function App() {
  useKeys({ ...GO, t: toggleDark }, true)
  const waiting = useLive<Overview>('overview')?.waiting ?? 0
  const [hash, setHash] = useState(location.hash)
  const [nav, setNav] = useState(false)
  useEffect(() => {
    const go = () => {
      setNav(false)
      if (location.hash.startsWith('#/story')) return
      const want = canonical(location.hash)
      if (want !== location.hash) history.replaceState(null, '', want)
      swap(want, () => setHash(want))
    }
    addEventListener('hashchange', go)
    return () => removeEventListener('hashchange', go)
  }, [])
  useEffect(() => {
    if (!nav) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') setNav(false) }
    addEventListener('keydown', key)
    return () => removeEventListener('keydown', key)
  }, [nav])
  const story = useStory(hash)
  const open = pages.find((p) => hash.startsWith(`#${p.path}`)) ?? pages[0]
  const id = callId(hash)
  if (hash.startsWith('#/apply')) return <Suspense fallback={<Wait />}><Apply /></Suspense>
  if (id) {
    return (
      <div className="call-app">
        <Suspense fallback={<Wait />}><CallPage interviewId={id} /></Suspense>
      </div>
    )
  }
  if (hash.startsWith('#/welcome')) return <Suspense fallback={<Wait />}><Wizard />{story}</Suspense>
  return (
    <div className="app" data-nav={nav || undefined}>
      <Feed />
      <header className="topbar">
        <button type="button" className="topbar__menu" aria-expanded={nav} aria-controls="app-rail" onClick={() => setNav((open) => !open)} aria-label={nav ? 'Close menu' : 'Open menu'}>
          {nav ? <X size={20} /> : <Menu size={20} />}
        </button>
        <span className="topbar__title">{open.name}</span>
      </header>
      {nav && <button type="button" className="rail-scrim" aria-label="Close menu" onClick={() => setNav(false)} />}
      <aside className="rail" id="app-rail" data-open={nav || undefined}>
        <div className="rail__brand"><FindrLogo /></div>
        <a className="rail__tour" data-key={STORY_KEY} href="#/story" aria-label="The story" title={`The story, over this page. The same key makes it small (${STORY_KEY})`}><Presentation size={18} /></a>
        <nav>
          {pages.filter((p) => !('foot' in p)).map((p) => (
            <Fragment key={p.path}>
              <a href={`#${p.path}`} data-key={`g ${p.key}`} title={`${p.name} (g ${p.key})`} aria-current={p === open ? 'page' : undefined}><p.icon size={18} />{p.name}{p.path === 'organization' && waiting > 0 && <span className="hx-count hx-count--accent" aria-label={`${waiting} waiting for you`}>{waiting}</span>}</a>
              {p === open && p.path === 'organization' && <OrgSections hash={hash} />}
              {p === open && p.path === 'suche' && <SucheSections hash={hash} />}
            </Fragment>
          ))}
        </nav>
        <span className="hx-spacer" />
        <nav aria-label="Workspace">
          {pages.filter((p) => 'foot' in p).map((p) => (
            <a key={p.path} href={`#${p.path}`} data-key={`g ${p.key}`} title={`${p.name} (g ${p.key})`} aria-current={p === open ? 'page' : undefined}><p.icon size={18} />{p.name}</a>
          ))}
        </nav>
        <Tour />
        <SetupLink />
        <StartOver />
        <Mode />
      </aside>
      <Suspense fallback={<Wait />}><open.Page /></Suspense>
      <Keys entries={paletteEntries(open.path)} />
      <Progress />
      {story}
    </div>
  )
}
