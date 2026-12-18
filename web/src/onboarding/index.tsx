import { Wand2 } from 'lucide-react'
import Wizard from './Wizard'

export default Wizard

/** Rail link back into setup. */
export function SetupLink() {
  return <a href="#/welcome" title="Set up Findr: company, data, rules and first goal"><Wand2 size={18} />Setup</a>
}

/* First open on a fresh server: go to setup once. Deep links (`#/...`) and anyone who has seen it are left alone. */
if (!localStorage.getItem('findr.welcome') && !location.hash.startsWith('#/')) {
  fetch('/api/suche/onboarding-wizard/should-start')
    .then((r) => (r.ok ? r.json() : { start: false }))
    .then((r: { start: boolean }) => { if (r.start && !localStorage.getItem('findr.welcome')) location.hash = '#/welcome' })
    .catch(() => {})
}
