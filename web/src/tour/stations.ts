import type { Hand } from './hand'

export type Station = { date: string; run: (h: Hand, say: (line: string) => void) => Promise<void> }

const CITY = 'Singapore'
const one = (css: string) => () => document.querySelector(css)
const named = (css: string, words: RegExp, not?: RegExp) => () =>
  [...document.querySelectorAll<HTMLElement>(css)].find((el) => { const t = `${el.getAttribute('aria-label') ?? ''} ${el.textContent}`; return words.test(t) && !not?.test(t) && !el.matches(':disabled') })
const get = async (path: string) => (await fetch(`/api/${path}`)).json()
const hired = () => get('management/overview').then((o) => o.people.hired as number)
/** The people the forecast misses, in a person's words: another number would be new demand on top. */
const sentence = async () => {
  const need = ((await get('needs')) as { region: string; required: number; available: number }[]).find((n) => n.region === CITY)
  return `${need ? Math.max(1, need.required - need.available) : 3} riders in ${CITY} for evenings and weekends from January`
}
/** What the dashboard said at the start, to compare at the end. */
let before: number | null = null

/** Opens a page over the side bar, as a person would; where it is folded away, by its address. */
async function open(h: Hand, hash: string) {
  const link = document.querySelector<HTMLElement>(`.rail a[href="#${hash}"]`)
  if (link?.checkVisibility() && link.getBoundingClientRect().left >= 0) await h.click(link)
  else location.hash = hash
  await h.rest(0.5) // the page change is a picture until it is done
  scrollTo(0, 0)
}

export const STATIONS: Station[] = [
  { date: '2026-12-18', run: async (h, say) => {
    await open(h, 'organization')
    const o = await get('management/overview')
    before = o.people.hired
    say(`${o.people.missing} riders are missing.`)
    const staffed = await h.see(one('.kiosk__figures > div'))
    if (staffed) await h.point(staffed)
    await h.rest(2.2)
    const places = await h.see(one('.ov-regions'))
    if (places) await h.point(places, true)
    await h.rest(2.4)
  } },
  { date: '2026-12-19', run: async (h, say) => {
    await open(h, 'auswertung')
    say('How many riders would be enough?')
    const grip = await h.see(one('.aw-grip'))
    if (grip) {
      await h.look(grip.closest('.aw-curve')!, true)
      await h.rest(0.8)
      await h.drag(grip, [-70, 70])
    }
    const way = await h.see(named('.aw-cover', /choose recommended/i), 1500)
    if (way) {
      say('Pick a way and a price.')
      await h.look(way.closest('.hx-panel')!, true)
      await h.rest(1.8)
      await h.click(way)
      await h.see(one('.aw-progress'))
      await h.rest(1.6)
    }
  } },
  { date: '2026-12-21', run: async (h, say) => {
    await open(h, 'suche')
    const start = await h.see(named('.satz button', /start the agents/i), 1500)
    const field = await h.see(one('#satz'))
    if (start && field) {
      say('Say who you need.')
      await h.click(field)
      await h.type(field as HTMLInputElement, await sentence())
      await h.rest(0.4)
      await h.click(start)
    }
    const chain = await h.see(one('.chain'))
    if (!chain) return
    say('Now the agents get to work.')
    await h.rest(0.6)
    await h.point(chain.querySelector('li') ?? chain)
    await h.rest(11)
  } },
  { date: '2026-12-28', run: async (h, say) => {
    await open(h, 'organization/decisions')
    const play = await h.see(named('main button', /play the demo/i))
    if (!play) return
    await h.click(play)
    say('This agent asks before it spends.')
    let last = ''
    for (let n = 0; n < 3; n++) {
      const place = await h.see(() => (document.querySelector('.en-ask h2')?.textContent !== last ? named('.en-opts .opt', /place the ad/i)() : null))
      if (!place) break
      last = document.querySelector('.en-ask h2')?.textContent ?? ''
      await h.rest(n ? 0.5 : 1.6)
      await h.click(place)
    }
    const allow = await h.see(named('main button', /yes, up to/i))
    if (!allow) return
    say('Small ads? Let it decide alone.')
    await h.rest(1.8)
    await h.click(allow)
    const alone = await h.see(named('.en-ask[role=status]', /decided alone/i))
    if (alone) { say('It placed this ad on its own.'); await h.point(alone); await h.rest(3.6) }
    const no = await h.see(() => /front page/i.test(document.querySelector('.en-ask h2')?.textContent ?? '') && named('.en-opts .opt', /don.t place it/i)())
    if (!no) return
    say('This one costs more, so it asks.')
    await h.rest(2.4)
    await h.click(no)
    await h.rest(1)
  } },
  { date: '2027-01-04', run: async (h, say) => {
    await open(h, 'gespraech')
    const done = await h.see(one('.iv-result'))
    if (!done) return
    say(`${done.querySelector('h2')?.textContent} finished the interview.`)
    await h.point(done, true)
    await h.rest(2.6)
    const all = await h.see(one('.iv-result .iv-all > summary'))
    if (all) { await h.click(all); await h.rest(3) }
  } },
  { date: '2027-01-08', run: async (h, say) => {
    const link = await h.see(one('.iv-result header a'), 1000)
    if (!link) return
    await h.click(link)
    await h.rest(0.5)
    scrollTo(0, 0)
    const yes = await h.see(() => /^hire /i.test(document.querySelector('.en-ask h2')?.textContent ?? '') && named('.en-opts .opt', /^\s*hire/i)())
    if (!yes) return
    say('You decide who gets the job.')
    await h.rest(2.2)
    await h.click(yes)
    await h.rest(1.4)
  } },
  { date: '2027-01-11', run: async (h, say) => {
    await open(h, 'organization/overview')
    const now = await hired()
    const figure = await h.see(named('.kiosk__figures > div', new RegExp(`(^|\\D)${now} hired`)))
    say(before !== null && now > before ? `${now} hired. It was ${before} before.` : `${now} hired so far.`)
    if (figure) await h.point(figure.querySelector('small') ?? figure)
    await h.rest(4)
  } },
]
