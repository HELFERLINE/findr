import { useState } from 'react'
import { Badge } from '../ui'

/** Fehlertext, den ein Mensch versteht: Netzwerkfehler heißt fast immer, dass der Server nicht läuft. */
export function errorText(e: unknown): string {
  const msg = e instanceof Error ? e.message : String(e)
  if (e instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(msg)) return 'Server not reachable – is make dev running?'
  if (/timeout/i.test(msg)) return 'The server did not answer in time – try again.'
  return msg.slice(0, 200)
}

/** POST an die API mit Timeout; wirft bei Netzwerkfehler, Timeout und 4xx/5xx mit lesbarer Meldung. */
export async function postJson(url: string, body?: unknown, timeoutMs = 20000): Promise<unknown> {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeoutMs)
  try {
    const r = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body ?? {}), signal: ctrl.signal })
    if ([502, 503, 504].includes(r.status)) throw new Error('Server not reachable – is make dev running?')  // Vite-Proxy ohne Backend
    if (!r.ok) {
      const t = await r.text().catch(() => '')
      let detail = t
      try { detail = JSON.parse(t).detail ?? t } catch { /* Text bleibt */ }
      throw new Error(`Server error ${r.status}: ${typeof detail === 'string' ? detail : JSON.stringify(detail)}`.slice(0, 200))
    }
    return await r.json().catch(() => ({}))
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw new Error('timeout')
    throw e
  } finally {
    clearTimeout(timer)
  }
}

/** Knopf-Zustand: welcher Knopf gerade läuft und welcher Fehler zu zeigen ist. Keine stillen Fehler. */
export function useAction() {
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState('')
  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key)
    setError('')
    try {
      return await fn()
    } catch (e) {
      setError(errorText(e))
    } finally {
      setBusy(null)
    }
  }
  return { busy, error, run, clear: () => setError('') }
}

export const ActionError = ({ error }: { error: string }) => (error ? <Badge tone="critical">{error}</Badge> : null)
