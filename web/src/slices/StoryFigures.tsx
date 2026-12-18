import data from './StoryPlans.json'

/** The forecast's own answer to "needs 20 riders from January" with the example data: `POST /api/auswertung/vorschau`, server/seed.py. */
export const TEAM = 6
export const MISSING = 20

export type Channel = 'board' | 'social' | 'direct' | 'team'
export const CHANNELS: { key: Channel; name: string }[] = [
  { key: 'board', name: 'Job boards' },
  { key: 'social', name: 'Social media' },
  { key: 'direct', name: 'Outreach' },
  { key: 'team', name: 'Referrals' },
]

/** One entry per person in the recommended plan: where they come from and in which week. */
export const PEOPLE: [Channel, number][] = [
  ['board', 3], ['social', 3], ['board', 4], ['social', 4], ['board', 5], ['board', 5], ['direct', 5], ['social', 5], ['team', 5], ['board', 6],
  ['board', 7], ['board', 7], ['direct', 7], ['social', 7], ['board', 8], ['social', 8], ['team', 8], ['board', 9], ['board', 9], ['social', 9],
]

/** `weeks` holds the arrival week of each of the 20 people. */
export const WAYS = [
  { name: 'Faster', eur: '€21,960', duration: 7, weeks: [2, 3, 3, 3, 4, 4, 4, 5, 5, 5, 5, 5, 5, 6, 6, 6, 7, 7, 7, 7] },
  { name: 'Recommended', eur: '€5,640', duration: 9, weeks: PEOPLE.map((p) => p[1]) },
  { name: 'Cheaper', eur: '€4,630', duration: 11, weeks: [3, 3, 4, 4, 5, 5, 5, 5, 6, 7, 7, 7, 7, 8, 8, 9, 9, 10, 10, 11] },
]

/** Ads as on the Decisions page (server/slices/entscheiden_demo.py). `by` is who says yes, as server/slices/entscheiden.py
 *  decides it: after some yeses to the same kind of question the person may let the agent go on alone, up to the dearest ad they agreed to. */
export const ADS: { eur: string; by: 'person' | 'agent' }[] = [
  { eur: '€180', by: 'person' }, { eur: '€450', by: 'person' }, { eur: '€320', by: 'person' },
  { eur: '€390', by: 'agent' }, { eur: '€180', by: 'agent' }, { eur: '€320', by: 'agent' },
]
export const BIG_AD = '€1,900'

/** The first invented interview in data/auswertung/beispiel_gespraeche.json. */
export const GUEST = { name: 'M. K.', score: '8/10', checks: ['Own e-bike', 'Evenings', 'Weekends'] }

export type Source = 'ansprache' | 'jobboerse' | 'social' | 'empfehlung' | 'vermittler'
export type Frame = {
  /** The interview that came in. */
  channel: Source
  good: boolean
  /** Lowest price at which all 20 are there by week 1, 2, 3 … */
  edge: (number | null)[]
  /** What the forecast recommends now. */
  plan: { weeks: number; eur: number; quality: number }
  channels: { key: Source; eur: number; quality: number }[]
}
/** Orders per week, what the forecast said after the first `known` weeks, and what the team of today can handle. */
export const EARLY = data.early
/** Written by scripts/story_plans.py with the forecast's own code. `PLANS`: per plan and frame its weeks, price in €10 and share of good interviews in %. */
export const FRAMES = data.frames as Frame[]
export const PLANS = data.plans as number[][]
export const SOURCES: { key: Source; name: string }[] = [
  { key: 'jobboerse', name: 'Job boards' },
  { key: 'social', name: 'Social media' },
  { key: 'ansprache', name: 'Outreach' },
  { key: 'empfehlung', name: 'Referrals' },
  { key: 'vermittler', name: 'Agency' },
]

export type Step = {
  title: string
  /** A person acts in this step, otherwise an agent does. */
  human?: boolean
  /** The live page that does this, and its name. */
  page: [hash: string, name: string]
  /** When each next beat of the step starts, in ms after the step opens. */
  beats: number[]
  /** How long the finished step stays while it plays by itself. */
  hold: number
}

const FORECAST: Step['page'] = ['#auswertung', 'Forecast'], DECISIONS: Step['page'] = ['#organization/decisions', 'Decisions']
export const STEPS: Step[] = [
  { title: 'Seen weeks ahead.', page: FORECAST, beats: [1300, 2500, 4300], hold: 2600 },
  { title: 'Say what you need.', human: true, page: FORECAST, beats: [2300, 2900], hold: 2600 },
  { title: 'Three ways.', page: FORECAST, beats: [900, 1500, 2100], hold: 3000 },
  { title: 'Pick one.', human: true, page: DECISIONS, beats: [900, 1250], hold: 1900 },
  { title: 'Agents find them.', page: ['#suche', 'Taking action'], beats: [900, 2000], hold: 2600 },
  { title: 'It learns when to ask.', human: true, page: DECISIONS, beats: [500, 1700, 2900, 4100, 5200, 6300, 8300], hold: 3200 },
  { title: 'Tom interviews them.', page: ['#gespraech', 'Interviews'], beats: [900, 1900, 2500, 3100, 3800], hold: 2200 },
  { title: 'Hire.', human: true, page: DECISIONS, beats: [800, 1250, 2300, 5300], hold: 1900 },
  { title: 'Every interview sharpens the plan.', page: FORECAST, beats: [800, 3200, 4700, 6200, 7700, 9200, 10700, 12400], hold: 4600 },
  { title: '', page: ['#organization', 'Dashboard'], beats: [900, 2100], hold: 4200 },
]
/** The last step is the closing picture and has no mark on the line. */
export const MARKS = STEPS.length - 1
