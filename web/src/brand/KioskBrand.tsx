import { useCallback, useEffect, useRef, useState } from 'react'
import FindrIntro from './FindrIntro'
import FindrLogo from './FindrLogo'
import './brand.css'

let played = false

/** The FINDR logo for the Kiosk header. The first time the Kiosk opens, the intro plays and lands here. */
export default function KioskBrand() {
  const [intro, setIntro] = useState(() => !played && !new URLSearchParams(location.search).has('nointro'))
  useEffect(() => { played = true }, [])
  const ref = useRef<HTMLSpanElement>(null)
  const target = useCallback(() => ref.current, [])
  const done = useCallback(() => setIntro(false), [])
  return (
    <span ref={ref} className="kiosk-brand">
      <FindrLogo height={36} className={intro ? 'is-waiting' : undefined} />
      {intro && <FindrIntro target={target} onDone={done} />}
    </span>
  )
}
