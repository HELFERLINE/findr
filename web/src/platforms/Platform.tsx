import ams from './ams.svg'
import facebook from './facebook.svg'
import indeed from './indeed.svg'
import instagram from './instagram.svg'
import karriere from './karriere.svg'
import linkedin from './linkedin.svg'
import telegram from './telegram.svg'
import tiktok from './tiktok.svg'
import whatsapp from './whatsapp.svg'
import willhaben from './willhaben.svg'
import './platform.css'

const LOGOS: [RegExp, string][] = [
  [/willhaben/i, willhaben], [/\bindeed\b/i, indeed], [/karriere\.at/i, karriere], [/\bAMS\b/, ams], [/facebook/i, facebook], [/instagram/i, instagram],
  [/linkedin/i, linkedin], [/tiktok/i, tiktok], [/telegram/i, telegram], [/whatsapp/i, whatsapp],
]

/** A source or channel by name, with the logo of every known platform it mentions. Anything else is just its name. */
export function PlatformName({ children: name }: { children: string }) {
  const logos = LOGOS.filter(([known]) => known.test(name)).slice(0, 2)
  if (!logos.length) return <>{name}</>
  return <span className="platform">{logos.map(([, src]) => <img key={src} src={src} alt="" />)}<span>{name}</span></span>
}
