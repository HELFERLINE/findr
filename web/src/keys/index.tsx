import Hints from './Hints'
import Palette, { type Entry } from './Palette'
import './keys.css'

export type { Entry }
export { useKeys } from './registry'

/** The hints on held Ctrl and the palette on Ctrl+K, once for the whole app. */
export default function Keys({ entries }: { entries: Entry[] }) {
  return <><Hints /><Palette entries={entries} /></>
}
