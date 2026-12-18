import type { Activity } from '../../api'
import type { Learned } from './data'

/** One thing an agent did, cut into what a glance needs: `strong` is the one word or number that matters. */
export type Entry = { id: string; at: number; agent: string; cost: number; before: string; strong: string; after: string; full: string[] }

const sum = (m: RegExpMatchArray[], i: number) => m.reduce((n, x) => n + Number(x[i] ?? 0), 0)
const places = (m: RegExpMatchArray[], i: number) => {
  const all = [...new Set(m.map((x) => x[i]))]
  return all.length > 2 ? `across ${all.length} towns` : `in ${all.join(' and ')}`
}
const scores = (m: RegExpMatchArray[]) => {
  const all = m.map((x) => Number(x[2])), low = Math.min(...all), high = Math.max(...all)
  return low === high ? `${low} of 10` : `${low} to ${high} of 10`
}
const n = (count: number, one: string) => `${count} ${one}${count === 1 ? '' : 's'}`
type Line = [before: string, strong: string, after: string]

/** Routine work comes many times a minute: entries of one kind close together become one line. */
const ROUTINE: [RegExp, (m: RegExpMatchArray[]) => Line][] = [
  [/^Test search of (\d+) profiles? in (.+)$/, (m) => ['Test search of ', n(sum(m, 1), 'profile'), ` ${places(m, 2)}`]],
  [/^Test round of (\d+) messages? in ([^,]+)(?:, (\d+) repl.*)?$/, (m) => ['Test round of ', n(sum(m, 1), 'message'), `, ${sum(m, 3)} ${sum(m, 3) === 1 ? 'reply' : 'replies'}, ${places(m, 2)}`]],
  [/^Video interview running with a candidate from (.+)$/, (m) => ['Started ', n(m.length, 'video interview'), ` ${places(m, 1)}`]],
  [/^Scored an interview in (.+): (\d+) of 10$/, (m) => m.length === 1 ? ['Scored an interview ', `${m[0][2]} of 10`, ` in ${m[0][1]}`] : ['Scored ', n(m.length, 'interview'), `, ${scores(m)}`]],
  [/^Booked a second interview in (.+)$/, (m) => ['Booked ', m.length === 1 ? '1 person' : `${m.length} people`, ` for a second interview ${places(m, 1)}`]],
  [/^Started A\/B test in ([^:]+): (.+)$/, (m) => ['Started ', n(m.length, 'A/B test'), m.length === 1 ? ` in ${m[0][1]}, ${m[0][2]}` : ` ${places(m, 1)}`]],
]
/** Long server sentences, shortened without promising more than they say. */
const SINGLE: [RegExp, (m: RegExpMatchArray) => Line][] = [
  [/^Follow-up draft to (.+?) \(.*Waiting for approval, nothing sent\.$/, (m) => ['Drafted a follow-up to ', m[1], ', waiting for approval']],
  [/^Follow-up: (.+?) has no date yet, sent two slots .* as a draft$/, (m) => ['Drafted two interview times for ', m[1], '']],
  [/^Search done: \d+ new talent pools?.*?, (\d+) new people,.*$/, (m) => ['Search done, ', n(Number(m[1]), 'new profile'), '']],
  [/^Plan updated: (.+): ([^:]+)$/, (m) => ['Plan updated to ', m[2], `, ${m[1]}`]],
  [/^Digging deeper on ([^,]+), .*: (.+)$/, (m) => ['Digging deeper on ', m[1], `, ${m[2]}`]],
]
const NUMBER = String.raw`€\d[\d.,]*\d|\b\d+(?:[.,]\d+)*%|\b[A-Z]\. [A-Z]\.`
const COUNT = String.raw`\b\d+ [a-z]+(?:-[a-z]+)?\b`

/** Splits any sentence around the one thing to see first: money, a share or a person, else a count, else the place. */
export function emphasize(text: string): Line {
  const m = text.match(new RegExp(NUMBER)) ?? text.match(new RegExp(COUNT)) ?? text.match(/(?<=\b(?:for|in|from) )[A-ZÄÖÜ]\p{L}+/u)
  return m ? [text.slice(0, m.index), m[0], text.slice(m.index! + m[0].length)] : [text, '', '']
}

const tidy = (text: string) => {
  const t = text.replace(/^(Talent memory|Follow-up): /, '').replace(/^Cold start, /, '').replace(/^Onboarding: onboarding/, 'Onboarding').replace(/ \(rules\)/, '')
  return t[0]?.toUpperCase() + t.slice(1)
}

/** Newest first. Routine entries of one agent within five minutes join the newest of their kind. */
export function entries(list: Activity[]): Entry[] {
  const groups: { kind: number; items: Activity[] }[] = []
  for (const a of list.toReversed()) {
    const kind = ROUTINE.findIndex(([re]) => re.test(a.text))
    const g = kind < 0 ? undefined : groups.find((x) => x.kind === kind && x.items[0].agent === a.agent && x.items[0].at - a.at < 300)
    if (g) g.items.push(a)
    else groups.push({ kind, items: [a] })
  }
  return groups.map(({ kind, items }) => {
    const { id, at, agent, text } = items[0]
    const single = SINGLE.find(([re]) => re.test(text))
    const [before, strong, after] = kind >= 0 ? ROUTINE[kind][1](items.map((x) => x.text.match(ROUTINE[kind][0])!))
      : single ? single[1](text.match(single[0])!) : emphasize(tidy(text))
    return { id, at, agent, cost: items.reduce((s, x) => s + x.cost_eur, 0), before, strong, after, full: items.map((x) => x.text) }
  })
}

/** What was learned, newest first: what happened, the rule drawn from it, what the agents do differently now.
 *  A job board keeps only its latest trust, a question only its latest answer. */
export type Lesson = { id: string; full: string; place: string; example: boolean; happened: string; line: Line; change: string }
export function lessons(learned: Learned[]): Lesson[] {
  const seen = new Set<string>()
  return learned.flatMap(({ id, rule, place = '', example = false }): Lesson[] => {
    const trust = rule.match(/^(.+?): (.+)\. Trust in this source is now (\d+)%, it started at (\d+)%$/)
    const choice = rule.match(/^Management (pays|saves) (€[\d,]+)(?: more)?(.*) \(“(.+)”\)$/)
    const test = rule.match(/^Picked "(.+)" in (.+): (\d+%) replies vs (\d+%)\./)
    const key = trust?.[1] ?? choice?.[4] ?? rule
    if (seen.has(key)) return []
    seen.add(key)
    const base = { id, full: rule, place, example }
    if (trust) {
      const up = Number(trust[3]) >= Number(trust[4])
      return [{ ...base, happened: trust[2], line: [`${trust[1]}: trust ${up ? 'up' : 'down'} from ${trust[4]}% to `, `${trust[3]}%`, ''], change: `People from there now rank ${up ? 'higher' : 'lower'}` }]
    }
    if (choice) {
      const pays = choice[1] === 'pays'
      return [{ ...base, happened: pays ? (choice[3].includes('earlier') ? 'You chose the faster way' : 'You chose the dearer way') : 'You chose the cheaper way', line: [pays ? 'You pay ' : 'You save ', choice[2], (pays ? ' more' : '') + choice[3].replace(' and waits', ' and wait')], change: 'The agents know this before the next search' }]
    }
    if (test) return [{ ...base, happened: `${test[3]} answered one message, ${test[4]} the other`, line: ['', `“${test[1]}”`, ' works better'], change: 'It stays, a new message runs against it' }]
    return [{ ...base, happened: '', line: emphasize(rule), change: '' }]
  })
}
