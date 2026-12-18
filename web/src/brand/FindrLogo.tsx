import { LIGHT, PANE, PANES, VIEW, WORD } from './geometry'
import './brand.css'

type Props = {
  /** Height in px; the width follows. */
  height?: number
  /** On dark ground (the phone frame), also in light mode: white with the lime light. */
  onDark?: boolean
  className?: string
  title?: string
}

/** The Findr logo, the one used everywhere: a house front shaped like an F, one window lit, and the word.
 * Follows the text colour; on dark ground it is white and the light is lime. */
export default function FindrLogo({ height = 28, onDark, className, title = 'Findr' }: Props) {
  const cls = ['findr-logo', onDark && 'findr-logo--on-dark', className].filter(Boolean).join(' ')
  return (
    <svg className={cls} viewBox={`${VIEW.x} ${VIEW.y} ${VIEW.w} ${VIEW.h}`} height={height} width={(height * VIEW.w) / VIEW.h} role="img" aria-label={title} fill="currentColor">
      <g>
        {PANES.map(([x, y]) => <rect key={`${x} ${y}`} x={x} y={y} width={PANE} height={PANE} rx={2} />)}
        <rect className="findr-logo__light" x={LIGHT.x} y={LIGHT.y} width={LIGHT.s} height={LIGHT.s} rx={3} />
        <path d={WORD} />
      </g>
    </svg>
  )
}
