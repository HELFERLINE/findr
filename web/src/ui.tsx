import type { ReactNode } from 'react'
import { Sparkles } from 'lucide-react'

/** Facts in one line, set apart by space. Empty ones fall out. */
export const Parts = ({ of }: { of: ReactNode[] }) => <span className="parts">{of.map((x, i) => x ? <span key={i}>{x}</span> : null)}</span>

export const Page = ({ title, meta, actions, children, className }: { title: string; meta?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) => (
  <main className={className ? `page ${className}` : 'page'}>
    <header className="page__head"><h1>{title}</h1>{meta}<span className="hx-spacer" />{actions}</header>
    {children}
  </main>
)

export const Panel = ({ title, meta, footer, children }: { title: ReactNode; meta?: ReactNode; footer?: ReactNode; children: ReactNode }) => (
  <section className="hx-panel">
    <header className="hx-panel__header"><h2 className="hx-panel__title">{title}</h2><span className="hx-spacer" />{meta}</header>
    <div className="hx-panel__body hx-stack">{children}</div>
    {footer && <footer className="hx-panel__footer">{footer}</footer>}
  </section>
)

export const Badge = ({ tone, children }: { tone: string; children: ReactNode }) => <span className="hx-badge" data-tone={tone}>{children}</span>

/** Ein Satz, der von einem Agent kommt. */
export const FromAgent = ({ children }: { children: ReactNode }) => <p className="ai"><Sparkles size={16} /><span>{children}</span></p>
