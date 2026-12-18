/** Small fetch helpers for the setup wizard. Errors come back as plain sentences. */
export const W = '/api/suche/onboarding-wizard'

export async function call<T = unknown>(method: string, url: string, body?: unknown, timeoutMs = 60000): Promise<T> {
  const ctl = new AbortController()
  const timer = setTimeout(() => ctl.abort(), timeoutMs)
  try {
    const r = await fetch(url, { method, signal: ctl.signal, headers: body === undefined ? {} : { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) })
    if (!r.ok) {
      let detail = ''
      try { detail = (await r.json()).detail } catch { /* not json */ }
      throw new Error(typeof detail === 'string' && detail ? detail : `The server said ${r.status}`)
    }
    return (await r.json()) as T
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw new Error('This took too long. Try again or skip this step.')
    if (e instanceof TypeError) throw new Error('The server cannot be reached. Is it running?')
    throw e
  } finally {
    clearTimeout(timer)
  }
}

/** Try the first URL; on 404 or error use the second. */
export async function either<T>(first: () => Promise<T>, second: () => Promise<T>): Promise<T> {
  try { return await first() } catch { return second() }
}

export type Goal = { text: string; role: string; region: string; count: number; start: string }
export type Insight = { id: string; kind: string; title: string; detail: string; numbers: Record<string, number>; region: string; place: string; confidence: number; suggested_goal: Goal | null }
export type Question = { key: string; text: string; chips: string[] }
export type CompanyDraft = {
  name: string; website: string; industry: string; locations: string[]; roles: string[]; tone: string; benefits: string[]; employment_model: string; offer?: string
}
export type Session = {
  id: string; step: number; done: boolean
  data: Partial<{
    demo: boolean; db_url: string; connection_id: string; company: CompanyDraft; read: boolean; how: string; connected: string[]; insights: Insight[]; questions: Question[]
    answers: Record<string, string>; rules: { budgets: Record<string, number>; threshold: number; mandates: boolean }; goal: string; kaltstart_id: string
  }>
}
