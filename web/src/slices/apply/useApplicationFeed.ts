import { useEffect, useRef } from 'react'
import { useItems } from '../../api'
import { toast } from '../../motion/toast'

/** Toasts for the manager while a live applicant goes through: new application, invited, hire question, onboarding started. Only for what happens after the page opened. */
export default function useApplicationFeed() {
  const candidates = useItems('candidates')
  const decisions = useItems('decisions')
  const onboardings = useItems('onboardings')
  const since = useRef(Date.now() / 1000)
  const told = useRef(new Set<string>())

  useEffect(() => {
    const once = (key: string, title: string, line: string) => {
      if (told.current.has(key)) return
      told.current.add(key)
      toast(title, line)
    }
    for (const c of candidates) {
      if (!c.source.startsWith('Application')) continue
      if (c.at > since.current) once(`new:${c.id}`, `New application from ${c.name}`, `${c.role} in ${c.region}. The checker looks at it now.`)
      if (c.stage === 'invited' && told.current.has(`new:${c.id}`)) once(`inv:${c.id}`, `${c.name} is invited to the interview`, 'The link is on their phone now.')
      if (c.stage === 'interviewed' && told.current.has(`new:${c.id}`)) once(`int:${c.id}`, `${c.name} finished the interview`, 'A hire decision is waiting in the Dashboard.')
    }
    for (const d of decisions) {
      if (d.kind === 'hire' && d.chosen === null && d.at > since.current) once(`dec:${d.id}`, 'Hire decision waiting', d.question)
    }
    for (const o of onboardings) {
      if (o.started && o.started > since.current) once(`onb:${o.id}`, `Onboarding started for ${o.name}`, `${o.steps.length} steps, ${o.company}`)
    }
  }, [candidates, decisions, onboardings])
}
